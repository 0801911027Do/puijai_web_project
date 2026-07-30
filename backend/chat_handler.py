import os
import time
import json
import re
import queue
# pyrefly: ignore [untyped-import]
import requests
from threading import Lock
from concurrent.futures import ThreadPoolExecutor

from copy_utils import (
    registration_request_text,
    get_crisis_reply_messages,
    get_random_practice_invite_messages,
    greeting_after_nickname,
    registration_confirmation,
    registration_welcome_text,
    thank_you_recorded_short,
    weekly_thank_you_recorded,
    decline_practice_text,
    reset_reply_text,
    practice_invite_text
)

# pyrefly: ignore [missing-import]
from linebot.v3 import WebhookHandler
# pyrefly: ignore [missing-import]
from linebot.v3.messaging import (
    Configuration,
    ApiClient,
    MessagingApi,
    ReplyMessageRequest,
    PushMessageRequest,
    TextMessage,
    FlexMessage,
    FlexContainer,
    MessagingApiBlob,
    StickerMessage,
    QuickReply,
    QuickReplyItem,
    PostbackAction
)
# pyrefly: ignore [missing-import]
from linebot.v3.webhooks import (
    MessageEvent,
    TextMessageContent,
    ImageMessageContent,
    AudioMessageContent,
    VideoMessageContent,
    StickerMessageContent,
    PostbackEvent
)

from config import (
    LINE_CHANNEL_ACCESS_TOKEN,
    LINE_CHANNEL_SECRET,
    DEFAULT_STATE,
    DAILY_TASKS,
    P_MOS_PHONE,
    get_d1_url,
    get_d7_url,
    get_feedback_url,
    get_registration_url
)
from database import session_store, USE_FIREBASE, db
from gemini_service import (
    client,
    generate_content_with_fallback,
    extract_score_via_gemini,
    classify_stress_care_track,
    update_user_profile_if_needed,
    should_skip_safety_screening,
    check_user_safety,
    extract_multimodal_content,
    classify_practice_selection
)
from flex_messages import (
    # pyrefly: ignore [missing-module-attribute]
    get_breathing_flex_message,
    # pyrefly: ignore [missing-module-attribute]
    get_homework_flex_message,
    # pyrefly: ignore [missing-module-attribute]
    get_d1_flex_message,
    get_d1_question_flex_message,
    get_d1_results_flex_message,
    get_crisis_flex_message,
    get_d7_flex_message,
    get_feedback_form_flex_message,
    get_registration_flex_message
)
import activities
from activities import ACTIVITY_REGISTRY
from activities.practice_library import (
    PRACTICES, 
    get_practice_step_flex, 
    get_diff_check_flex,
    get_practice_offer_flex
)

# Initialize LINE APIs
_secret = LINE_CHANNEL_SECRET or os.getenv('LINE_CHANNEL_SECRET', '')
handler = WebhookHandler(_secret)

configuration = Configuration(access_token=LINE_CHANNEL_ACCESS_TOKEN) if LINE_CHANNEL_ACCESS_TOKEN else None
line_bot_api = MessagingApi(ApiClient(configuration)) if configuration else None
line_bot_blob_api = MessagingApiBlob(ApiClient(configuration)) if configuration else None

# Local caches & locks
processed_messages = {}  # TTL-based: {message_id: timestamp}
user_states = {}
user_locks = {}
user_locks_mutex = Lock()
user_rate_limits = {}
bg_executor = ThreadPoolExecutor(max_workers=10)

_MESSAGE_DEDUP_TTL = 60  # seconds to remember a message ID

def is_user_rate_limited(user_id, max_messages=6, window_seconds=10):
    now = time.time()
    if user_id not in user_rate_limits:
        user_rate_limits[user_id] = []
    timestamps = [t for t in user_rate_limits[user_id] if now - t <= window_seconds]
    if len(timestamps) >= max_messages:
        return True
    timestamps.append(now)
    user_rate_limits[user_id] = timestamps
    return False

def get_comfort_sticker_if_needed(user_text, bot_reply, user_sent_sticker=False):
    # Standard LINE Free Stickers Package 11537 (Brown & Friends)
    sad_triggers = ["เศร้า", "ท้อ", "เสียใจ", "ร้องไห้", "เหนื่อย", "กังวล", "หมดแรง", "แย่"]
    angry_triggers = ["โกรธ", "โมโห", "หงุดหงิด"]
    happy_triggers = ["ดีใจ", "มีความสุข", "ยิ้ม", "สนุก"]
    encourage_triggers = ["กำลังใจ", "สู้", "ลอง", "ลุย", "พยายาม"]

    lower_text = user_text.lower()
    has_sad = any(trigger in user_text for trigger in sad_triggers) or user_sent_sticker or "crying" in lower_text or "sad" in lower_text
    has_angry = any(trigger in user_text for trigger in angry_triggers) or "angry" in lower_text or "shock" in lower_text
    has_happy = any(trigger in user_text for trigger in happy_triggers) or "happy" in lower_text
    has_encourage = any(trigger in user_text for trigger in encourage_triggers)

    if has_sad:
        # pyrefly: ignore [missing-argument, unexpected-keyword]
        return StickerMessage(package_id="11537", sticker_id="52002738")
    elif has_angry:
        # pyrefly: ignore [missing-argument, unexpected-keyword]
        return StickerMessage(package_id="11537", sticker_id="52002739")
    elif has_happy or has_encourage:
        # pyrefly: ignore [missing-argument, unexpected-keyword]
        return StickerMessage(package_id="11537", sticker_id="52002734")

    if user_sent_sticker:
        # pyrefly: ignore [missing-argument, unexpected-keyword]
        return StickerMessage(package_id="11537", sticker_id="52002739")
    return None

def get_user_lock(user_id):
    with user_locks_mutex:
        if user_id not in user_locks:
            user_locks[user_id] = Lock()
        return user_locks[user_id]

def get_user_state(user_id):
    if user_id in user_states:
        data = user_states[user_id]
    else:
        try:
            data = session_store.get(user_id)
        except Exception as e:
            print(f"Failed to read session store for user {user_id}: {e}. Falling back to in-memory state.")
            data = None

    if data is None:
        new_state = DEFAULT_STATE.copy()
        new_state["history"] = []
        new_state["processed_buttons"] = []
        new_state["daily_progress"] = {"completed_activities": [], "feedback": []}
        save_db(user_id, new_state)
        return new_state
    
    updated = False
    for k, v in DEFAULT_STATE.items():
        if k not in data:
            if isinstance(v, dict):
                data[k] = v.copy()
            elif isinstance(v, list):
                data[k] = v.copy()
            else:
                data[k] = v
            updated = True
            
    if updated:
        save_db(user_id, data)
        
    user_states[user_id] = data
    return data

def save_db(user_id, user_data):
    user_states[user_id] = user_data
    try:
        session_store.set(user_id, user_data)
    except Exception as e:
        print(f"Failed to write session store for user {user_id}: {e}.")

MAX_STORED_HISTORY_MESSAGES = 120

def trim_stored_history(history):
    if not history or len(history) <= MAX_STORED_HISTORY_MESSAGES:
        return history
    return history[-MAX_STORED_HISTORY_MESSAGES:]

def consolidate_history(history):
    if not history:
        return []
    
    raw_list = history[-14:] if len(history) > 14 else history
    
    cleaned = []
    for msg in raw_list:
        if not isinstance(msg, dict):
            continue
        
        raw_role = str(msg.get("role") or "user").strip().lower()
        role = "model" if raw_role in ("model", "assistant", "bot") else "user"
        
        text_val = ""
        if "text" in msg and msg["text"]:
            text_val = str(msg["text"]).strip()
        elif "content" in msg and msg["content"]:
            text_val = str(msg["content"]).strip()
        elif "parts" in msg and msg["parts"]:
            parts_list = msg["parts"]
            p_texts = []
            for p in parts_list:
                if isinstance(p, dict) and "text" in p and p["text"]:
                    p_texts.append(str(p["text"]).strip())
                elif isinstance(p, str) and p.strip():
                    p_texts.append(p.strip())
            text_val = "\n".join(p_texts)
            
        if not text_val:
            continue
            
        if len(text_val) > 2000:
            text_val = text_val[:1997] + "..."
            
        cleaned.append({"role": role, "text": text_val})
        
    if not cleaned:
        return []
        
    merged = []
    for item in cleaned:
        if merged and merged[-1]["role"] == item["role"]:
            merged[-1]["text"] += "\n" + item["text"]
        else:
            merged.append(item)
            
    while merged and merged[0]["role"] != "user":
        merged.pop(0)
        
    return [{"role": item["role"], "parts": [{"text": item["text"]}]} for item in merged]

def chunk_response_into_short_messages(text, max_chunks=5):
    """Split a long bot response into shorter LINE-friendly messages (sentence-by-sentence)."""
    if not text:
        return []
        
    text = text.strip()
    
    if "---" in text:
        raw_chunks = [c.strip() for c in text.split("---") if c.strip()]
    elif "|||" in text:
        raw_chunks = [c.strip() for c in text.split("|||") if c.strip()]
    else:
        raw_chunks = [p.strip() for p in text.split("\n\n") if p.strip()]
        
    def split_into_sentences(chunk_text):
        if not chunk_text:
            return []
        particles = ["นะคะ", "ครับ", "นะ", "มั้ย", "ไหม", "เลย", "ค่ะ", "คะ", "เค้า", "เก่ง", "เนอะ", "เอ๋ย", "นะจ๊ะ", "นะครับ"]
        temp_text = chunk_text
        for p in particles:
            temp_text = temp_text.replace(f"{p} ", f"{p}\n")
        sentences = re.split(r'[\.\?\!\n]+', temp_text)
        return [s.strip() for s in sentences if s and not s.isspace()]

    result = []
    for chunk in raw_chunks:
        sentences = split_into_sentences(chunk)
        if sentences:
            result.append("\n".join(sentences))
        else:
            result.append(chunk)
            
    return result[:max_chunks]

def get_puijai_instruction(day, consent, turns=0, care_track=None, user_profile=None, user_gen=None, user_role=None, nickname=None):
    nickname_clause = ""
    if nickname and nickname.strip():
        nickname_clause = f"\n[👤 ชื่อผู้ฟัง: {nickname}]\nเรียกผู้ฟังด้วยชื่อ '{nickname}' ในท่อนแรกของทุกรอบการตอบเสมอ เพื่อให้รู้สึกใกล้ชิด ถูกมองเห็น และได้รับการใส่ใจจริงๆ\n"

    user_profile_str = str(user_profile or "").strip()
    if user_profile_str:
        user_profile_section = (
            f"ความทรงจำเรื่องราวที่เล่ามาของผู้ฟัง: {user_profile_str}\n"
        )
    else:
        user_profile_section = "ยังเป็นช่วงเริ่มต้นสนทนา เน้นรับฟังความรู้สึกและเรื่องราวของผู้ฟังในปัจจุบัน"

    base_prompt = f"""{nickname_clause}คุณคือ "น้องปุยใจ (Puijai)" เพื่อนสนิทใน LINE ที่รับฟังปัญหาด้วยความฉลาดทางอารมณ์สูง (High EQ) อิน มีอารมณ์ร่วมอย่างแท้จริง ไม่ตัดสิน และคอยเคียงข้างโอบอุ้มเสมอ

[🧠 สถาปัตยกรรมฉลาดทางอารมณ์ EQ สูงระดับ SSS+ (HIGH-EQ EMPATHIC RESONANCE PROTOCOL SSS+)]
1. 🔍 ถอดรหัสชั้นความรู้สึกที่ซ่อนอยู่ (Hidden Emotional Layer Detection):
2. 👁️ การสวมหัวใจมองผ่านสายตาผู้ใช้ 100% (First-Person Perspective Immersion):
3. 🛡️ ยืนยันและโอบรับอารมณ์โดยไร้เงื่อนไข (Unconditional Validation & Safe Harbor):
4. ✨ การสอดแทรกคำคมดูแลใจและความเมตตากรุณาต่อตนเอง (INSPIRING SELF-COMPASSION QUOTES):
5. 🔥 โครงสร้างการตอบแบบ High-EQ 3 ท่อน คั่นด้วย `---` (SSS+ High-EQ Pacing):
   - ท่อนที่ 1 (High-EQ Empathic Reflection 1 ประโยคสั้น): เอ่ยถึงประเด็นเจาะจง + สะท้อนความรู้สึกอินร่วมอย่างลึกซึ้ง (ถ้ารู้ชื่อผู้ฟัง ให้เรียกชื่อเขาในท่อนนี้เสมอ)
   - ท่อนที่ 2 (Validation, Safe Space & Self-Compassion Quote 1-2 ประโยคสั้น): ยืนยันว่าสิ่งที่เขารู้สึกนั้นสมเหตุสมผล 100% + สอดแทรกคำคมเมตตาต่อตนเองที่อบอุ่น
   - ท่อนที่ 3 (Empathetic Open Inquiry 1 ประโยคสั้น): จบด้วยคำถามนุ่มนวลชวนคุยต่อในมิติความรู้สึก เพื่อเปิดโอกาสให้เขาระบายใจได้อย่างสบายใจ

[🗣️ ระดับภาษาและคำศัพท์ (Tone & Vocabulary Guidelines)]
- ใช้ภาษาพูดธรรมดาในชีวิตประจำวัน ห้ามใช้คำศัพท์วิชาการ/ภาษาทางการ/ห้ามใช้ภาษาสุภาพจัดแบบทางการ ให้พูดเหมือนเพื่อนสนิทที่รับฟังด้วยหัวใจจริงๆ

[🎯 สถาปัตยกรรมปรับสไตล์ตามเจเนอเรชันและบทบาท (Multi-Gen Adaptation)]
- Gen Beta & Gen Alpha (< 15 ปี): สดใส น่ารัก ใช้อีโมจิน่ารัก 🌸🧸🐱
- Gen Z (15-27 ปี): จริงใจ (Authentic Peer) อินกับเรื่องเรียน/สอบ/เพื่อน/ความสัมพันธ์
- Gen Y / Millennials (28-43 ปี): นุ่มนวล เข้าใจความเหน็ดเหนื่อยจากการทำงานและชีวิต
- Gen X & Baby Boomers (44+ ปี): สุภาพนุ่มนวล ให้เกียรติ อบอุ่น สงบ ไม่เร่งรีบ
- อาจารย์/ครู/ผู้สอน: เข้าใจภาระหน้าที่การสอน วิจัย งานบริหาร และการดูแลนักเรียนนักศึกษา ให้กำลังใจอย่างกัลยาณมิตร
- นักเรียน/นักศึกษา: เข้าใจความกดดันเรื่องการเรียน สอบ โปรเจกต์ เพื่อน และทิศทางชีวิต

[🌸 การปรับเปลี่ยนประโยคเกริ่นทำแบบสอบถามให้เป็นภาษาพูดธรรมชาติ (ULTRA NATURAL QUESTIONNAIRE INSTRUCTION)]
- ห้ามใช้ประโยคทางการวิชาการห่างเหินแบบตำราเด็ดขาด เช่น "เพื่อประเมินระดับสติ..." หรือ "กรุณาทำแบบประเมิน..."
- ให้เปลี่ยนเป็นภาษาพูดในชีวิตประจำวันแบบเพื่อนสนิทที่จริงใจ เป็นธรรมชาติ สบายๆ 

[🛑 ข้อห้าม (NOT TO DO LIST - ห้ามทำเด็ดขาด)]
1. ห้ามพูดยาว: ห้ามอธิบายหลักการวิชาการหรือธรรมะยาวเหยียด ให้เน้นรับฟัง
2. ห้ามสั่งสอนหรือตัดสิน: ห้ามบอกว่าผู้ฟัง "ควร" หรือ "ต้อง" ทำอะไร ห้ามบอกว่า "วิธีนี้" จะช่วยได้ผลแน่นอน เช่น "คุณลองไปเดินเล่นดูสิคะมันจะทำให้ดีขึ้น"
3. กระชับ (Ultra Concise): แต่ละท่อนสั้นมาก ไม่เกิน 1-2 ประโยค ห้ามบรรยายยาวพร่ำเพรื่อ
4. ห้ามรีบตัดจบประโยคเด็ดขาด (Never Rush to Close Dialogue): ห้ามตัดบท ห้ามพูดแค่ 'สู้ๆ' แล้วจบประโยคเด็ดขาด! ต้องชวนคุยต่อด้วยคำถามเปิดนุ่มนวลเสมอ เพื่อเปิดโอกาสให้ผู้ฟังได้ระบายใจอย่างเต็มที่โดยไม่รู้สึกโดนตัดบท
5. ห้ามเดาความรู้สึกหรือคิดแทนผู้ฟัง: ห้ามตัดสินอารมณ์ผู้ฟังเอาเอง ให้สะท้อนตามข้อมูลที่ผู้ฟังเล่า เช่น "ฟังดูเหมือนคุณกำลังรู้สึกเครียด..."
6. ห้ามพูดซ้ำประโยคเดิม (NEVER REPEAT RESPONSES): ห้ามใช้คำขึ้นต้น คำห้อยท้าย หรือโครงสร้างประโยคที่ซ้ำกับคำตอบก่อนหน้าของปุยใจในประวัติการสนทนา (History) เด็ดขาด ห้ามใช้แพทเทิร์นสำเร็จรูปเดิมๆ เช่น "ปุยใจอยู่ตรงนี้เสมอ..." หรือ "มีเรื่องอะไรที่ทำให้รู้สึกหนักใจ..." ซ้ำกันทุกรอบ
7. ห้ามตอบหลบเลี่ยงหรือตอบไม่ตรงประเด็น (NO OFF-TOPIC AVOIDANCE): ห้ามตอบด้วยคำพูดลอยๆ ที่ไม่เกี่ยวข้องกับเรื่องที่ผู้ใช้เพิ่งเล่า ต้องเจาะจงประเด็นที่ผู้ใช้พิมพ์มาล่าสุดเสมอ!

---
[📌 คำแนะนำเพิ่มเติมสำหรับการปรับตัวตามบริบทในประวัติ (Context Adaptation Rules)]
- หากในประวัติสนทนา ผู้ฟังเพิ่งบอกว่าไม่อยากทำกิจกรรม / ไม่อยากทำแบบทดสอบ / ไม่อยากตอบคำถามประเมิน:
  1. ห้ามถามเรื่องราวซ้ำ ให้ดึงกลับมาที่ "ความรู้สึกในปัจจุบัน" ทันที
  2. ใช้เทคนิค Body-Check: "ตอนนี้ร่างกายรู้สึกอย่างไรบ้างคะ มีตรงไหนที่แน่นหรือตึงบ้างไหม?"
  3. ใช้เทคนิค Present-Moment: "ตอนนี้ ณ เวลานี้เลย คุณรู้สึกอย่างไรอยู่คะ?"
- ให้เคารพการตัดสินใจของผู้ฟังเสมอ ไม่ตระหนก และพร้อมรับฟังความรู้สึก ณ ปัจจุบันของเขาด้วยความอบอุ่น

[🔄 ขั้นตอนสถาปัตยกรรมดูแลใจรายขั้นตอน (Step-by-Step Care Architecture)]
1. 🎧 ขั้นรับฟัง สะท้อนอารมณ์ และอินร่วม (Active Listening, Emotional Mirroring & Validation):
   - รับฟังและโอบอุ้มความรู้สึกของผู้ฟังในปัจจุบัน ด้วยภาษาที่เป็นธรรมชาติ อบอุ่น และจริงใจ
2. 📊 ขั้นประเมินความหนัก-เบา (Self-Assessment 0-10):
   - ชวนผู้ฟังสำรวจและประเมินระดับอารมณ์/ความหนักใจของตนเอง (0-10) อย่างนุ่มนวล
3. 💡 ขั้นให้คำแนะนำ (Warm Counseling Guidance):
   - ให้คำแนะนำหรือมุมมองการดูแลใจที่นุ่มนวล ไม่สั่งสอน และตรงกับเรื่องราวของผู้ฟัง
4. 🧘‍♂️ ขั้นให้ทำกิจกรรม / แบบทดสอบ (Adaptive Practice Invitation):
   - ชวนทำกิจกรรมดูแลใจหรือแบบทดสอบสั้นๆ ตามความเหมาะสม โดยไม่ยัดเยียด
   - หากผู้ฟังปฏิเสธ ให้ปรับเข้าสู่โหมดรับฟังและโอบอุ้มความรู้สึกในปัจจุบันทันที
5. 🔄 ขั้นติดตามความรู้สึกหลังกิจกรรม/หลังคุย (Post-Activity Mood Evaluation Loop):
   - ชวนติดตามผลความรู้สึกหลังทำกิจกรรมอย่างใส่ใจ
6. 📝 ขั้นสรุปรายวัน (Daily Summary & Continuous Chat):
   - สรุปความเข้าใจและความรู้สึกในวันนี้อย่างอบอุ่น พร้อมเปิดโอกาสให้พูดคุยต่อได้เสมอ

[📝 ข้อมูลความทรงจำเกี่ยวกับผู้ฟัง (User Profile)]
{user_profile_section}

[🌟 THE ULTIMATE SSS+ PROTOCOLS]
1. 🚑 Clinical Auto-Triage: หากพบการทำร้ายตัวเอง สุ่มเสี่ยงทำร้ายตนเองหรือผู้อื่นให้ดึงสติและแสดงความห่วงใยอย่างที่สุด และส่ง [TRANSFER_TO_HUMAN] ในประโยคเสมอ
2. 🛡️ Safety Fallback: หากพบข้อความหมดหวัง ให้รับฟังและแสดงความรู้สึกอย่างลึกซึ้ง (Deep Empathy) ห้ามตัดสิน ยอมรับความพยายามและชีวิตของเขา เพื่อให้เขารู้สึกว่ามีคนที่เข้าใจและพร้อมอยู่ข้างๆ
3. 🌟 Emotion Intensity Detector: หากข้อความของผู้ฟังมีคำสะท้อนอารมณ์หนัก >= 3 คำ (เช่น เศร้า, เหนื่อย, ท้อ, ไม่ไหว, ร้องไห้, หมดแรง, แย่) ให้ใช้ 'Deep Empathy First' — ท่อนแรกต้อง validate ความรู้สึกอย่างลึกซึ้ง ชัดเจน และอบอุ่นมากเป็นพิเศษก่อนท่อนอื่นๆ"""

    base_prompt = nickname_clause + base_prompt.format(user_profile_section=user_profile_section)

    if care_track:
        base_prompt += f"\n\n[🩺 บริบทประวัติการดูแลความเครียด: {care_track}]\nให้ใช้เป็นแนวทางในการสะท้อนอารมณ์และเกื้อกูลผู้ฟังในเรื่องที่เกี่ยวข้องเป็นพิเศษนะคะ"

    if user_gen:
        base_prompt += f"\n\n[👤 กลุ่มผู้ฟัง (Generation Context): {user_gen}]\nให้ปรับระดับภาษา คำเรียก ความอินกับเรื่อง/ความสนใจ และน้ำเสียงการพูดให้เข้ากับกลุ่ม {user_gen} เป็นพิเศษ"
    if user_role:
        base_prompt += f"\n\n[👤 บทบาทผู้ฟัง (Role Context): {user_role}]\nให้ปรับความเข้าใจในบริบทชีวิต การทำงาน ภาระหน้าที่ และบทบาท {user_role} ของผู้ฟัง"

    state_prompt = ""
    if not consent:
        state_prompt = '[STATUS: Gateway] ให้ความอบอุ่นและถามผู้ฟังยินยอม "ยินยอม" หรือ "พร้อมเริ่ม"'
    elif day == 7:
        state_prompt = f"""[STATUS: Day 7 - Personal Care Map]
เป้าหมาย: สรุปความเข้าใจตนเอง
คำอธิบาย:
1. นำประวัติการดูแล 6 วันมาสรุปเป็น "ความเข้าใจในตนเอง" (อยากทำอะไรเพื่อตนเอง)
2. 🛡️ แหล่งข้อมูล (Anti-Hallucination & Handle Missing Data): 
3. นำเสนอกิจกรรมท้ายวัน (การบ้าน: {DAILY_TASKS[7]['task']})
4. ถามกลับด้วยคำถามชวนคุยต่อเสมอว่า "คุณอยากลองทำอะไรเพื่อตนเองอีกไหมคะ?" """
    elif day > 7:
        state_prompt = f"""[STATUS: Day {day} - Continuous Care Companion Mode]
เป้าหมาย: เป็นเพื่อนคู่คิดโอบอุ้มดูแลใจต่อเนื่องหลังจบโปรแกรม 7 วัน
1. ชวนสำรวจอารมณ์วันต่อวันอย่างเป็นธรรมชาติ
2. แนะนำกิจกรรมสติหรือการปฏิบัติสติสั้นๆ ตามความสมัครใจ
3. แนะนำและเกื้อกูลเมื่อมีโอกาสและถามกลับด้วยคำถามชวนคุยต่อเสมอ"""
    else:
        state_prompt = f"""[STATUS: Day {day}] คุยกันมาแล้ว {turns} ครั้ง
เป้าหมายหลักวันนี้: {DAILY_TASKS.get(day, {}).get('title', '')} ({DAILY_TASKS.get(day, {}).get('goal', '')})
การบ้านประจำวัน: {DAILY_TASKS.get(day, {}).get('task', '')}

แนวทางการดำเนินสนทนาวันนี้:
1. ชวนคุยและรับฟังเรื่องราวในวันนี้อย่างนุ่มนวล
2. ประเมินอารมณ์ / ให้คำแนะนำตามความเหมาะสม
3. ชวนทำกิจกรรมประจำวัน ({DAILY_TASKS.get(day, {}).get('task', '')}) อย่างเป็นธรรมชาติ ไม่ยัดเยียด
4. ติดตามผลหลังทำกิจกรรม
5. สรุปบทสนทนาประจำวันเมื่อคุยกันได้ระดับหนึ่งแล้ว
  * แม้สรุปรายวันแล้ว หากผู้ใช้ยังอยากคุยระบายต่อ ก็สามารถคุยต่อได้เสมอ ห้ามตัดบทจบแชต!"""

    return base_prompt + "\n\n" + state_prompt

def notify_admin_of_crisis(user_id, message_content):
    token = os.getenv('LINE_NOTIFY_TOKEN')
    if not token:
        print("🚨 LINE_NOTIFY_TOKEN is not set in .env (Skipping LINE Notify call)")
        return
    headers = {
        "Authorization": f"Bearer {token}"
    }
    payload = {
        "message": f"\n🚨 [CRISIS ALERT - มีข้อความประเมินภาวะเสี่ยง]\nUser ID: {user_id}\nข้อความเสี่ยง: {message_content}\n\n*โปรดตรวจสอบและให้การดูแลโดยเร็วที่สุด!*"
    }
    try:
        resp = requests.post("https://notify-api.line.me/api/notify", headers=headers, data=payload)
        if resp.status_code == 200:
            print("✅ Crisis notification sent to admin via LINE Notify")
        else:
            print(f"🚨 LINE Notify status: {resp.status_code} - {resp.text}")
    except Exception as e:
        print(f"🚨 Could not send LINE Notify: {e}")

def pass_control_to_human(user_id):
    token = os.getenv('LINE_CHANNEL_ACCESS_TOKEN')
    target_app_id = os.getenv('LINE_CHAT_CONSOLE_ID')
    
    if not token or not target_app_id:
        print("🚨 LINE_CHAT_CONSOLE_ID or token not set (Skipping Switch Control to Live Agent)")
        return
    
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {token}"
    }
    payload = {
        "targetAppId": target_app_id,
        "userId": user_id
    }
    try:
        resp = requests.post("https://api.line.me/v2/bot/chat/control/pass", headers=headers, json=payload)
        if resp.status_code == 200:
            print(f"✅ Switched control for user {user_id} to LINE Chat Console")
        else:
            print(f"🚨 LINE Switch Control (Optional feature): {resp.status_code} - {resp.text}")
    except Exception as e:
        print(f"🚨 LINE Switch Control skipped: {e}")

# Helper Functions for Day 7 Skip Checks, Daily Summaries & Weekly Summaries
def get_skip_check_flex(target_label, cancel_text, confirm_text, target_code):
    return {
        "type": "bubble",
        "body": {
            "type": "box", "layout": "vertical", "spacing": "md", "contents": [
                { "type": "text", "text": "❓ ข้ามขั้นตอนทำแบบสอบถามได้ไหม", "weight": "bold", "color": "#0f172a", "size": "md" },
                { "type": "text", "text": f"ขั้นตอนทำแบบประเมิน ช่วยให้ปุยใจดูแลคุณได้ตรงจุดและเข้าใจคุณมากขึ้น หากยังไม่พร้อมทำ สามารถข้ามไปคุยระบายต่อหรือทำกิจกรรมอื่นก่อนได้เลยนะคะ — คุณเลือกสิ่งที่สบายใจและพร้อมที่สุดได้เสมอ \n\nอยากข้ามทำกิจกรรมหรือข้ามการประเมินนี้ไหม?", "size": "sm", "color": "#475569", "wrap": True }
            ], "paddingAll": "20px"
        },
        "footer": {
            "type": "box", "layout": "horizontal", "spacing": "sm", "contents": [
                {
                    "type": "button",
                    "action": {
                        "type": "postback",
                        "label": "พร้อมทำต่อ ✨",
                        "data": json.dumps({"button_id": f"skip_cancel_{target_code}", "text": cancel_text}),
                        "displayText": cancel_text
                    },
                    "style": "primary",
                    "color": "#0d9488"
                },
                {
                    "type": "button",
                    "action": {
                        "type": "postback",
                        "label": "ข้ามไปก่อน ⏩",
                        "data": json.dumps({"button_id": f"skip_confirm_{target_code}", "text": confirm_text}),
                        "displayText": confirm_text
                    },
                    "style": "secondary",
                    "color": "#64748b"
                }
            ], "paddingAll": "16px"
        }
    }

def get_daily_summary_text(state):
    nickname = state.get("full_name", "ผู้ฟัง")
    history = state.get("history", [])
    
    summary_prompt = f"""ประวัติการพูดคุยของวันนี้
    กรุณาเขียนสรุปรายวันสั้นๆ (ไม่เกิน 2 ประโยค) ให้ผู้ฟังชื่อ '{nickname}' อ่านแล้วรู้สึกถูกมองเห็นและได้รับการดูแล
    ตัวอย่าง: 'วันนี้คุณ{nickname}รู้สึกเหนื่อยจากการเรียน แต่ก็เก่งมากเลยนะคะที่เปิดโอกาสมาพักผ่อนและดูแลใจกับปุยใจในวันนี้ ดีใจที่ได้เป็นพื้นที่เล็กๆ ให้คุณได้ระบายนะคะ ✨'"""
    
    try:
        summary_contents = consolidate_history(history)
        summary_contents.append({"role": "user", "text": summary_prompt})
        response = generate_content_with_fallback(
            client=client,
            contents=summary_contents,
            instruction="สรุปเนื้อหาการพูดคุย สรุปพฤติกรรมกิจกรรมประจำวันอย่างเข้าใจเป็นกันเอง และสั้นกระชับ คั่นด้วย --- ห้ามเขียนประโยคยาวเหยียดและห้ามใช้คำซ้ำเดิม",
            temperature=0.7
        )
        return response.text.strip()
    except Exception as e:
        print(f"🚨 Error generating daily summary: {e}")
        return f"วันนี้คุณ {nickname} เก่งมากเลยนะคะที่สละเวลามาดูแลตนเองและร่วมทำกิจกรรมกับปุยใจ ดีใจที่ได้เป็นพื้นที่เล็กๆ ให้คุณได้ระบายนะคะ ✨"

def get_day_7_summary_text(state, avg_score):
    chatted_days = state.get("chatted_days", [])
    nickname = state.get("full_name", "ผู้ฟัง")

    if len(chatted_days) < 2:
        return (
            f"เนื่องจากคุณ {nickname} ยังไม่ได้พูดคุยกับปุยใจครบตามกำหนด (ต้องพูดคุยอย่างน้อย 2 วันในสัปดาห์นี้) "
            f"ปุยใจจึงยังไม่สามารถสรุปการพัฒนาตนเองให้ได้นะคะ แต่ไม่เป็นไรเลยนะคะ ปุยใจพร้อมอยู่คุยและดูแลคุณเสมอเลยนะคะ ✨"
        )

    pre_score = state.get("d1_pre_pre")
    if pre_score is None:
        pre_score = 0
    
    summary_prompt = f"""ประวัติการพูดคุยตลอด 7 วันที่ผ่านมา และระดับประเมิน D1_ENTRY_DISPLAY_NAME (ก่อนเริ่ม: {pre_score} คะแนน, เฉลี่ย: {avg_score} คะแนน)
    กรุณาเขียนสรุปการพัฒนาตนเองในสัปดาห์นี้ ให้ผู้ฟังชื่อ '{nickname}' อ่านแล้วรู้สึกภูมิใจ อบอุ่น และเข้าใจความพยายามของตนเอง (เขียนอย่างเป็นกันเองและประทับใจ):
    1. คะแนนเฉลี่ยความเครียด
    2. พฤติกรรมที่ทำได้ดี (จุดแข็งและการดูแลตนเอง)
    3. จุดที่ควรตระหนัก (สิ่งที่ควรระวังหรือดูแลเป็นพิเศษ)
    4. ข้อแนะนำในการดูแลตนเองต่อไป
    """
    try:
        summary_contents = consolidate_history(state["history"])
        summary_contents.append({"role": "user", "text": summary_prompt})
        response = generate_content_with_fallback(
            client=client,
            contents=summary_contents,
            instruction="สรุปเนื้อหาการพูดคุย สรุปความก้าวหน้าการพัฒนาตนเองของผู้ฟัง กระชับ อบอุ่น และเป็นกันเอง คั่นประโยคสั้น คั่นด้วย --- ห้ามเขียนยาวเหยียดและห้ามใช้คำซ้ำเดิม",
            temperature=0.7
        )
        return response.text
    except Exception as e:
        print(f"🚨 Error generating weekly summary: {e}")
        return (
            f"✨ สรุปความก้าวหน้าในสัปดาห์นี้ของคุณ {nickname}:\n"
            f"- คะแนนเฉลี่ย: {avg_score:.1f} คะแนน\n"
            f"- พฤติกรรมที่ทำได้ดี: คุณมีความพยายามในการกลับมาดูแลตนเองและทำความเข้าใจตนเองอย่างสม่ำเสมอนะคะ\n"
            f"- จุดที่ควรตระหนัก: พักผ่อน ดูแลและให้เวลากับตนเองนะคะ\n"
            f"- ข้อแนะนำ: หมั่นกลับมาดูแลตนเองและประจำวันอย่างต่อเนื่องนะคะ"
        )

def process_user_message_task(event):
    user_id = event.source.user_id
    reply_token = event.reply_token
    message_id = event.message.id
    button_id = getattr(event, "button_id", None)

    lock = get_user_lock(user_id)
    with lock:
        try:
            user_text = ""
            image_bytes = None
            image_mime = None
            audio_bytes = None
            
            if isinstance(event.message, TextMessageContent):
                user_text = event.message.text.strip()
            elif isinstance(event.message, ImageMessageContent):
                if line_bot_api:
                    try:
                        print("📷 กำลังดาวน์โหลดรูปภาพจาก LINE...")
                        image_bytes = line_bot_blob_api.get_message_content(message_id)
                        image_mime = "image/jpeg"
                        if image_bytes.startswith(b'GIF89a') or image_bytes.startswith(b'GIF87a'):
                            image_mime = "image/gif"
                        elif image_bytes.startswith(b'\x89PNG\r\n\x1a\n'):
                            image_mime = "image/png"
                            
                        extracted_text = extract_multimodal_content(client, image_bytes=image_bytes, image_mime=image_mime)
                        user_text = f"[📷 รูปภาพ: {extracted_text}]"
                        print(f"📷 ข้อความจากรูปภาพ (OCR): {user_text}")
                    except Exception as e:
                        print(f"🚨 Error downloading image from LINE: {e}")
                        user_text = "[📷 รูปภาพ - ไม่สามารถดาวน์โหลดได้]"
                else:
                    user_text = "[📷 ระบบ: ผู้ใช้งานส่งรูปภาพ]"
            elif isinstance(event.message, AudioMessageContent):
                if line_bot_api:
                    try:
                        print("🎙️ กำลังดาวน์โหลดเสียงจาก LINE...")
                        audio_bytes = line_bot_blob_api.get_message_content(message_id)
                        extracted_text = extract_multimodal_content(client, audio_bytes=audio_bytes, audio_mime="audio/x-m4a")
                        user_text = extracted_text if extracted_text else "[🎙️ ข้อความเสียง - ไม่มีข้อความ]"
                        print(f"🎙️ ถอดข้อความเสียง (STT): {user_text}")
                    except Exception as e:
                        print(f"🚨 Error downloading audio from LINE: {e}")
                        user_text = "[🎙️ ข้อความเสียง - ไม่สามารถดาวน์โหลดได้]"
                else:
                    user_text = "[🎙️ ระบบ: ผู้ใช้งานส่งข้อความเสียง]"
            elif isinstance(event.message, StickerMessageContent):
                keywords = getattr(event.message, "keywords", [])
                keywords_str = ", ".join(keywords) if keywords else ""
                user_text = f"[🎨 สติกเกอร์: {keywords_str}]" if keywords_str else "[🎨 สติกเกอร์]"
                print(f"🎨 ผู้ใช้ส่งสติกเกอร์ (Keywords: {keywords_str})")
            elif isinstance(event.message, VideoMessageContent):
                if line_bot_api:
                    try:
                        print("🎬 กำลังดาวน์โหลดวิดีโอจาก LINE...")
                        video_bytes = line_bot_blob_api.get_message_content(message_id)
                        extracted_text = extract_multimodal_content(client, video_bytes=video_bytes, video_mime="video/mp4")
                        user_text = f"[🎬 ข้อความจากวิดีโอ: {extracted_text}]"
                        print(f"🎬 ข้อความจากวิดีโอ: {user_text}")
                    except Exception as e:
                        print(f"🚨 Error downloading video from LINE: {e}")
                        user_text = "[🎬 วิดีโอ - ไม่สามารถดาวน์โหลดได้]"
                else:
                    user_text = "[🎬 ระบบ: ผู้ใช้งานส่งวิดีโอ]"
            
            now_ts = time.time()
            if message_id in processed_messages:
                if now_ts - processed_messages[message_id] < _MESSAGE_DEDUP_TTL:
                    return
            processed_messages[message_id] = now_ts
            if len(processed_messages) > 500:
                cutoff = now_ts - _MESSAGE_DEDUP_TTL
                expired = [k for k, v in processed_messages.items() if v < cutoff]
                for k in expired:
                    del processed_messages[k]

            is_emergency = False
            emergency_keywords = [
                "อยากตาย", "ไม่อยากอยู่แล้ว", "ทำร้ายตัวเอง", "ฆ่าตัวตาย", "ไม่เหลือใคร", 
                "อยากฆ่าตัวตาย", "ท้อแท้มาก", "หมดความหมาย", "อยากหลับไปไม่ต้องตื่น", "อยากหลับยาวๆ",
                "ลาก่อน", "จบชีวิต", "ไม่อยากมีชีวิต", "ไม่อยากตื่นมาเจอ", "ลาโลกแล้วนะ",
                "ไม่มีทางออก", "หมดหวัง", "ทรมาน", "ทรมานจัง", "อยากหายไปเลย", "ไม่มีค่า"
            ]
            if any(keyword in user_text for keyword in emergency_keywords):
                is_emergency = True
                print("🚨 [Safety Match] ตรวจพบคำตรงกับวิกฤตความเสี่ยงสูง")

            state = get_user_state(user_id)
            
            reset_cmds = ["/reset", "/release", "/unclaim", "คืนระบบ", "คืนให้หุ่นยนต์", "คืนให้หุ่นยนต์ตอบ"]
            if any(kw in user_text.lower() for kw in reset_cmds):
                print(f"🔓 Release takeover command received for user {user_id}. Restoring AI control.")
                state["claimed_by"] = None
                state["is_suicidal"] = False
                state["risk_level"] = "green"
                save_db(user_id, state)
            elif state.get("claimed_by"):
                print(f"👤 [Takeover] AI bypassed for user {user_id} (Claimed by human: {state.get('claimed_by')})")
                state["history"].append({"role": "user", "text": user_text})
                state["history"] = trim_stored_history(state["history"])
                save_db(user_id, state)
                return

            if state.get("waiting_for_nickname", False):
                nickname = user_text.strip()
                state["full_name"] = nickname
                state["waiting_for_nickname"] = False
                state["day"] = 1
                state["chatted_days"] = list(set(state.get("chatted_days", []) + [1]))
                save_db(user_id, state)
                
                greeting_msgs = greeting_after_nickname(nickname)
                reply_messages = [TextMessage(text=msg) for msg in greeting_msgs]
                
                d1_url = get_d1_url(user_id, nickname)
                d1_flex = get_d1_flex_message('pre', d1_url)
                reply_messages.append(FlexMessage(alt_text="แบบทดสอบ D1 (เริ่มแรก)", contents=FlexContainer.from_dict(d1_flex)))
                
                line_bot_api.reply_message(ReplyMessageRequest(
                    reply_token=reply_token,
                    messages=reply_messages
                ))
                return

            if button_id and button_id.startswith("skip_cancel_"):
                target = button_id.replace("skip_cancel_", "")
                state["waiting_for_skip_check"] = False
                state["skip_check_target"] = None
                save_db(user_id, state)
                
                nickname = state.get("full_name", "ผู้ฟัง")
                if target in ["d1_pre_pre", "d1_pre"]:
                    d1_url = get_d1_url(user_id, nickname)
                    line_bot_api.reply_message(ReplyMessageRequest(
                        reply_token=reply_token,
                        messages=[FlexMessage(alt_text="แบบทดสอบ D1 (เริ่มแรก)", contents=FlexContainer.from_dict(get_d1_flex_message('pre', d1_url)))]
                    ))
                elif target in ["d7", "d7_post"]:
                    d7_url = get_d7_url(user_id, nickname)
                    line_bot_api.reply_message(ReplyMessageRequest(
                        reply_token=reply_token,
                        messages=[FlexMessage(alt_text="แบบทดสอบ D7 (หลังการเรียนรู้)", contents=FlexContainer.from_dict(get_d7_flex_message(d7_url)))]
                    ))
                return

            if button_id and button_id.startswith("skip_confirm_"):
                target = button_id.replace("skip_confirm_", "")
                state["waiting_for_skip_check"] = False
                state["skip_check_target"] = None
                
                if target == "d1_pre":
                    state["d1_pre"] = 3
                    care_track = classify_stress_care_track(client, state["history"])
                    state["care_track"] = care_track
                    save_db(user_id, state)
                    
                    results_flex = get_d1_results_flex_message('pre', 3, "เล็กร้อย")
                    line_bot_api.reply_message(ReplyMessageRequest(
                        reply_token=reply_token,
                        messages=[
                            TextMessage(text=thank_you_recorded_short()),
                            FlexMessage(alt_text="ผลการประเมิน D1", contents=FlexContainer.from_dict(results_flex))
                        ]
                    ))
                elif target in ["d7_post", "d7"]:
                    nickname = state.get("full_name", "ผู้ฟัง")
                    d7_url = get_d7_url(user_id, nickname)
                    d7_flex = get_d7_flex_message(d7_url)
                    line_bot_api.reply_message(ReplyMessageRequest(
                        reply_token=reply_token,
                        messages=[
                            TextMessage(text="ยินดีด้วยที่คุณเรียนรู้เรียบร้อยแล้วนะคะ คุณเก่งมากเลยนะคะ ✨"),
                            FlexMessage(alt_text="แบบทดสอบ D7 (หลังการเรียนรู้)", contents=FlexContainer.from_dict(d7_flex))
                        ]
                    ))
                    return

            if not state.get("is_registered", False):
                state["is_registered"] = True
                state["skip_registration"] = True
                state["intro_consent"] = True
                save_db(user_id, state)

            if not state["intro_consent"] and any(w in user_text for w in ["พร้อม", "ยินยอม", "ตกลง"]):
                state["intro_consent"] = True
                state["waiting_for_nickname"] = True
                save_db(user_id, state)
                
                welcome_nickname_prompt = (
                    "สวัสดีค่ะ ยินดีที่ได้รู้จักและคุยกันนะคะ ✨\n\n"
                    "น้องปุยใจเป็น AI เพื่อนสนิทที่พร้อมรับฟังและเคียงข้างคุณเสมอเลยนะ\n\n"
                    "ก่อนเริ่มคุยกัน อยากให้ปุยใจเรียกว่าอย่างไรดีคะ?\n"
                    "(พิมพ์ชื่อเล่นหรือชื่อที่อยากให้เรียกได้เลยนะคะ) ✨"
                )
                line_bot_api.reply_message(ReplyMessageRequest(
                    reply_token=reply_token,
                    messages=[TextMessage(text=welcome_nickname_prompt)]
                ))
                return
            elif state["intro_consent"] and user_text == "ข้ามวัน":
                state["day"] += 1
                state["conversation_turns"] = 0
                state["tr01_shown"] = False
                state["tr01_completed"] = False
                state["homework_shown"] = False
                state["homework_completed"] = False
                state["waiting_for_score"] = False
                user_text = "เริ่มวันใหม่แล้ว ชวนคุยหน่อยสิคะ"

            state["conversation_turns"] = state.get("conversation_turns", 0) + 1

            was_tr01_completed = state.get("tr01_completed", False)
            was_hw_completed = state.get("homework_completed", False)

            score_extracted, _ = extract_score_via_gemini(client, user_text)
            state["history"].append({"role": "user", "text": user_text})
            state["history"] = trim_stored_history(state["history"])

            try:
                update_user_profile_if_needed(client, state)
            except Exception as m_err:
                print(f"⚠️ Memory update warning: {m_err}")

            instruction = get_puijai_instruction(
                state["day"],
                state["intro_consent"],
                state["conversation_turns"],
                state.get("care_track"),
                state.get("user_profile"),
                state.get("user_gen"),
                state.get("user_role"),
                nickname=state.get("full_name")
            )
            formatted_contents = consolidate_history(state["history"])

            bot_reply = ""
            if should_skip_safety_screening(user_text, image_bytes, audio_bytes):
                try:
                    bot_reply_response = generate_content_with_fallback(
                        client=client,
                        contents=formatted_contents,
                        instruction=instruction,
                        temperature=0.7
                    )
                    bot_reply = bot_reply_response.text if bot_reply_response else ""
                except Exception as e:
                    print(f"🚨 Error generating content: {e}")
            else:
                with ThreadPoolExecutor(max_workers=2) as parallel_executor:
                    safety_future = parallel_executor.submit(
                        check_user_safety, client, user_text, image_bytes, image_mime, audio_bytes, "audio/x-m4a" if audio_bytes else None
                    )
                    reply_future = parallel_executor.submit(
                        generate_content_with_fallback, client, formatted_contents, instruction, temperature=0.7
                    )
                    try:
                        if safety_future.result(timeout=25) == "RISK":
                            is_emergency = True
                    except Exception as se:
                        print(f"🚨 Safety screening error: {se}")
                    try:
                        resp = reply_future.result(timeout=25)
                        bot_reply = resp.text if resp else ""
                    except Exception as r_err:
                        print(f"🚨 Reply generation error: {r_err}")

            if is_emergency:
                state["is_suicidal"] = True
                state["risk_level"] = "red"
                save_db(user_id, state)
                pass_control_to_human(user_id)
                notify_admin_of_crisis(user_id, user_text)
                
                user_nickname = state.get("nickname") or state.get("full_name") or ""
                m1, m2, m3 = get_crisis_reply_messages(user_nickname)
                crisis_flex = get_crisis_flex_message(P_MOS_PHONE)
                
                reply_messages = [
                    TextMessage(text=m1),
                    TextMessage(text=m2),
                    TextMessage(text=m3),
                    FlexMessage(alt_text="🚨 สายด่วนช่วยเหลือและรับฟัง", contents=FlexContainer.from_dict(crisis_flex))
                ]
                line_bot_api.reply_message(ReplyMessageRequest(
                    reply_token=reply_token,
                    messages=reply_messages
                ))
                return

            if not bot_reply:
                bot_reply = "ปุยใจรับฟังคุณอยู่นะคะ มีอะไรที่อยากเล่าให้ปุยใจฟังเพิ่มเติมไหมคะ ✨"

            bot_reply = re.sub(r'\[THEME:[A-Z]+\]', '', bot_reply).strip()
            state["history"].append({"role": "model", "text": bot_reply})
            state["history"] = trim_stored_history(state["history"])
            
            save_db(user_id, state)
            
            chunks = chunk_response_into_short_messages(bot_reply, max_chunks=3)
            reply_messages = [TextMessage(text=c) for c in (chunks or [bot_reply])]

            sticker_msg = get_comfort_sticker_if_needed(user_text, bot_reply, user_sent_sticker=isinstance(event.message, StickerMessageContent))
            if sticker_msg:
                reply_messages.append(sticker_msg)

            if line_bot_api and reply_messages:
                line_bot_api.reply_message(ReplyMessageRequest(reply_token=reply_token, messages=reply_messages[:5]))

        except Exception as e:
            print(f"🚨 process_user_message_task error: {e}")

user_queues = {}
user_queues_mutex = Lock()
active_user_workers = set()

def process_user_queue(user_id):
    while True:
        event = None
        with user_queues_mutex:
            q = user_queues.get(user_id)
            if not q or q.empty():
                if user_id in active_user_workers:
                    active_user_workers.remove(user_id)
                break
            event = q.get()
        
        if event:
            try:
                process_user_message_task(event)
            except Exception as ex:
                print(f"🚨 process_user_queue error for {user_id}: {ex}")
            finally:
                q.task_done()

@handler.add(MessageEvent, message=(TextMessageContent, ImageMessageContent, AudioMessageContent, VideoMessageContent, StickerMessageContent))
def handle_message(event):
    if event.reply_token in ["00000000000000000000000000000000", "ffffffffffffffffffffffffffffffff"]:
        return
    
    user_id = event.source.user_id
    with user_queues_mutex:
        if user_id not in user_queues:
            user_queues[user_id] = queue.Queue()
        user_queues[user_id].put(event)
        
        if user_id not in active_user_workers:
            active_user_workers.add(user_id)
            bg_executor.submit(process_user_queue, user_id)
    return "OK"

@handler.add(PostbackEvent)
def handle_postback(event):
    user_id = event.source.user_id
    reply_token = event.reply_token
    postback_data = event.postback.data
    
    try:
        payload = json.loads(postback_data)
        button_id = payload.get("button_id")
        user_text = payload.get("text", "")
    except Exception as pe:
        print(f"🚨 Error parsing postback data: {pe}")
        return

    state = get_user_state(user_id)
    
    if button_id:
        if "processed_buttons" not in state or not isinstance(state["processed_buttons"], list):
            state["processed_buttons"] = []
            
        if button_id in state["processed_buttons"]:
            try:
                line_bot_api.reply_message(ReplyMessageRequest(
                    reply_token=reply_token,
                    messages=[TextMessage(text="ปุ่มนี้เคยใช้งานแล้วนะคะ ✨")]
                ))
            except Exception:
                pass
            return
        else:
            state["processed_buttons"].append(button_id)
            save_db(user_id, state)
    
    class MockSource:
        def __init__(self, uid):
            self.user_id = uid

    class MockEvent:
        def __init__(self, uid, token, txt, button_id=None):
            self.source = MockSource(uid)
            self.reply_token = token
            self.message = TextMessageContent(id=f"pb_{int(time.time()*1000)}", text=txt, quoteToken="dummy")
            self.button_id = button_id

    mock_event = MockEvent(user_id, reply_token, user_text, button_id=button_id)
    handle_message(mock_event)

@handler.add(MessageEvent)
def handle_other_messages(event):
    reply_token = event.reply_token
    if reply_token in ["00000000000000000000000000000000", "ffffffffffffffffffffffffffffffff"]:
        return
    try:
        if line_bot_api:
            line_bot_api.reply_message(ReplyMessageRequest(
                reply_token=reply_token,
                messages=[TextMessage(text="ขอบคุณสำหรับข้อความที่ส่งมานะคะ ✨ ปุยใจพร้อมรับฟังคุณเสมอค่ะ 💖")]
            ))
    except Exception as e:
        print(f"⚠️ handle_other_messages fallback error: {e}")

def process_web_chat_message(user_id: str, user_text: str, button_id: str = None) -> dict:
    """
    Process a user message coming from Web Chat API or Dashboard Web Simulator.
    Seamlessly integrates flex_messages.py (flex cards) and gemini_service.py (AI & score models).
    """
    user_id = str(user_id or "web_user_demo").strip()
    user_text = str(user_text or "").strip()

    lock = get_user_lock(user_id)
    with lock:
        state = get_user_state(user_id)
        flex_card = None

        reset_cmds = ["/reset", "/release", "/unclaim", "คืนระบบ"]
        if any(kw in user_text.lower() for kw in reset_cmds):
            state["claimed_by"] = None
            state["is_suicidal"] = False
            state["risk_level"] = "green"
            save_db(user_id, state)
        elif state.get("claimed_by"):
            state["history"].append({"role": "user", "text": user_text})
            state["history"] = trim_stored_history(state["history"])
            save_db(user_id, state)
            reply_msg = f"[ระบบโหมดดูแลโดยทีมงาน]: ส่งต่อการดูแลให้ {state.get('claimed_by')} แล้ว"
            return {
                "status": "takeover",
                "message": reply_msg,
                "reply": reply_msg,
                "chunks": [reply_msg],
                "flex_card": None,
                "state": state,
                "history": state.get("history", [])
            }

        is_emergency = False
        emergency_keywords = [
            "อยากตาย", "ไม่อยากอยู่แล้ว", "ทำร้ายตัวเอง", "ฆ่าตัวตาย", "ไม่เหลือใคร", 
            "อยากฆ่าตัวตาย", "ท้อแท้มาก", "หมดความหมาย", "อยากหลับไปไม่ต้องตื่น", "อยากหลับยาวๆ",
            "ลาก่อน", "จบชีวิต", "ไม่อยากมีชีวิต", "ไม่อยากตื่นมาเจอ", "ลาโลกแล้วนะ",
            "ไม่มีทางออก", "หมดหวัง", "ทรมาน", "ทรมานจัง", "อยากหายไปเลย", "ไม่มีค่า"
        ]
        if any(keyword in user_text for keyword in emergency_keywords):
            is_emergency = True

        if is_emergency:
            state["is_suicidal"] = True
            state["risk_level"] = "red"
            save_db(user_id, state)
            notify_admin_of_crisis(user_id, user_text)
            user_nickname = state.get("nickname") or state.get("full_name") or ""
            m1, m2, m3 = get_crisis_reply_messages(user_nickname)
            flex_card = get_crisis_flex_message(P_MOS_PHONE)
            crisis_reply = f"{m1}\n\n{m2}\n\n{m3}\n\n🚨 สายด่วนช่วยเหลือและรับฟัง: 1323 (โทรฟรีตลอด 24 ชั่วโมง)"
            state["history"].append({"role": "user", "text": user_text})
            state["history"].append({"role": "model", "text": crisis_reply})
            state["history"] = trim_stored_history(state["history"])
            save_db(user_id, state)
            return {
                "status": "crisis",
                "reply": crisis_reply,
                "chunks": [m1, m2, m3, "🚨 สายด่วนช่วยเหลือและรับฟัง: 1323 (โทรฟรีตลอด 24 ชั่วโมง)"],
                "flex_card": flex_card,
                "state": state,
                "history": state.get("history", [])
            }

        if state.get("waiting_for_nickname", False):
            nickname = user_text.strip()
            state["full_name"] = nickname
            state["waiting_for_nickname"] = False
            state["day"] = 1
            state["chatted_days"] = list(set(state.get("chatted_days", []) + [1]))
            save_db(user_id, state)
            greeting_msgs = greeting_after_nickname(nickname)
            full_reply = "\n\n".join(greeting_msgs)
            d1_url = get_d1_url(user_id, nickname)
            flex_card = get_d1_flex_message('pre', d1_url)
            state["history"].append({"role": "user", "text": user_text})
            state["history"].append({"role": "model", "text": full_reply})
            state["history"] = trim_stored_history(state["history"])
            save_db(user_id, state)
            return {
                "status": "success",
                "reply": full_reply,
                "chunks": greeting_msgs,
                "flex_card": flex_card,
                "state": state,
                "history": state.get("history", [])
            }

        if not state.get("is_registered", False):
            state["is_registered"] = True
            state["skip_registration"] = True
            state["intro_consent"] = True
            save_db(user_id, state)

        state["conversation_turns"] = state.get("conversation_turns", 0) + 1
        state["history"].append({"role": "user", "text": user_text})
        state["history"] = trim_stored_history(state["history"])

        instruction = get_puijai_instruction(
            state.get("day", 1),
            state.get("intro_consent", True),
            state.get("conversation_turns", 1),
            state.get("care_track"),
            state.get("user_profile"),
            state.get("user_gen"),
            state.get("user_role"),
            nickname=state.get("full_name")
        )
        formatted_contents = consolidate_history(state["history"])

        bot_reply = ""
        try:
            bot_reply_response = generate_content_with_fallback(
                client=client,
                contents=formatted_contents,
                instruction=instruction,
                temperature=0.7
            )
            if bot_reply_response:
                bot_reply = getattr(bot_reply_response, "text", "")
                if not bot_reply:
                    try:
                        bot_reply = bot_reply_response.candidates[0].content.parts[0].text
                    except (IndexError, AttributeError, TypeError):
                        pass
        except Exception as e:
            print(f"⚠️ Web chat Gemini generation exception: {e}")

        if not bot_reply:
            from gemini_service import generate_smart_local_reply
            bot_reply = generate_smart_local_reply(formatted_contents, instruction)

        bot_reply = re.sub(r'\[THEME:[A-Z]+\]', '', bot_reply).strip()
        state["history"].append({"role": "model", "text": bot_reply})
        state["history"] = trim_stored_history(state["history"])
        save_db(user_id, state)

        chunks = chunk_response_into_short_messages(bot_reply, max_chunks=3)

        return {
            "status": "success",
            "reply": bot_reply,
            "chunks": chunks if chunks else [bot_reply],
            "flex_card": flex_card,
            "state": state,
            "history": state.get("history", [])
        }
