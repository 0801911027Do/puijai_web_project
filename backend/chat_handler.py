from copy_utils import registration_request_text, get_crisis_reply_messages, get_random_practice_invite_messages
import os
import time
import json
import re
import queue
# pyrefly: ignore [untyped-import]
import requests
from threading import Lock
from concurrent.futures import ThreadPoolExecutor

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
from copy_utils import (
    greeting_after_nickname,
    registration_confirmation,
    registration_welcome_text,
    thank_you_recorded_short,
    weekly_thank_you_recorded,
    decline_practice_text,
    reset_reply_text,
    practice_invite_text
)

# Initialize LINE APIs
_secret = LINE_CHANNEL_SECRET if LINE_CHANNEL_SECRET else "dummy_secret_for_local_testing"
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
    sad_triggers = ["😭", "😢", "😥", "😞", "😔", "เสียใจ", "เศร้า", "หน่วง", "กังวล", "หนักใจ", "นอนไม่หลับ", "ล้า", "หมดแรง", "เหนื่อย", "ท้อ"]
    angry_triggers = ["😡", "😠", "😤", "โกรธ", "โมโห", "ไม่พอใจ", "หงุดหงิด"]
    happy_triggers = ["😊", "😄", "😃", "ดีใจ", "สบายใจ", "เยี่ยม", "ชื่นใจ", "ขอบคุณ", "ดีขึ้น"]
    encourage_triggers = ["กำลังใจ", "สู้", "ลุย", "ไหว", "พยายาม"]

    lower_text = user_text.lower()
    has_sad = any(trigger in user_text for trigger in sad_triggers) or user_sent_sticker or "crying" in lower_text or "sad" in lower_text
    has_angry = any(trigger in user_text for trigger in angry_triggers) or "angry" in lower_text or "shock" in lower_text
    has_happy = any(trigger in user_text for trigger in happy_triggers) or "happy" in lower_text or "ดี" in lower_text
    has_encourage = any(trigger in user_text for trigger in encourage_triggers)

    if has_sad:
        # Comforting / hug bear
        # pyrefly: ignore [missing-argument, unexpected-keyword]
        return StickerMessage(package_id="11537", sticker_id="52002738")
    elif has_angry:
        # Supportive / listening bear
        # pyrefly: ignore [missing-argument, unexpected-keyword]
        return StickerMessage(package_id="11537", sticker_id="52002739")
    elif has_happy:
        # Encouraging / happy bear
        # pyrefly: ignore [missing-argument, unexpected-keyword]
        return StickerMessage(package_id="11537", sticker_id="52002734")
    elif has_encourage:
        # Cheering bear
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

# Hard cap on how many messages we keep in state["history"] in the database.
# consolidate_history() below already limits what's *sent to Gemini* per
# turn (last 14), but the stored history itself was never trimmed, so a
# 30-day daily-check-in program could accumulate thousands of entries per
# user over time (DB bloat, slower get()/set(), bigger takeover-history
# payloads). This keeps enough for review/continuity without growing forever.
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
        
    # Merge consecutive turns with the same role (Gemini API requires alternating roles)
    merged = []
    for item in cleaned:
        if merged and merged[-1]["role"] == item["role"]:
            merged[-1]["text"] += "\n" + item["text"]
        else:
            merged.append(item)
            
    # Ensure first turn is 'user'
    while merged and merged[0]["role"] != "user":
        merged.pop(0)
        
    return [{"role": item["role"], "parts": [{"text": item["text"]}]} for item in merged]

def chunk_response_into_short_messages(text, max_chunks=5):
    """Split a long bot response into shorter LINE-friendly messages (sentence-by-sentence)."""
    if not text:
        return []
        
    text = text.strip()
    
    # 1. แยกด้วยตัวคั่นกำหนดเอง '---' หรือ '|||'
    if "---" in text:
        raw_chunks = [c.strip() for c in text.split("---") if c.strip()]
    elif "|||" in text:
        raw_chunks = [c.strip() for c in text.split("|||") if c.strip()]
    else:
        # 2. แยกตามวรรคว่าง เพื่อให้ได้ข้อความย่อยก่อน
        raw_chunks = [p.strip() for p in text.split("\n\n") if p.strip()]
        
    def split_into_sentences(chunk_text):
        if not chunk_text:
            return []
        particles = ["คะ", "ครับ", "ค่ะ", "ใช่ไหม", "ไหม", "เลย", "นะคะ", "นะ", "น้า", "จ้า", "จ้ะ", "เอ่ย", "นะฮะ", "นะครับ"]
        temp_text = chunk_text
        for p in particles:
            temp_text = temp_text.replace(f"{p} ", f"{p}\n")
        sentences = re.split(r'[\.\?\!\n]+', temp_text)
        return [s.strip() for s in sentences if s and not s.isspace()]

    result = []
    for chunk in raw_chunks:
        sentences = split_into_sentences(chunk)
        if not sentences:
            continue

        current = ""
        for sentence in sentences:
            if len(current) + len(sentence) + (1 if current else 0) <= 50:
                # pyrefly: ignore [unknown-name]
                current = f"{current} {sentence}".strip() if current else sentence
            else:
                if current:
                    result.append(current)
                current = sentence
        if current:
            result.append(current)

    return result[:max_chunks] if result else [text]


def get_puijai_instruction(day, consent, turns=0, care_track=None, user_profile=None, user_gen=None, user_role=None, nickname=None):
    # Build nickname-aware prompt prefix
    nickname_clause = ""
    if nickname and nickname.strip():
        nickname_clause = f"\n[👤 ชื่อผู้ฟัง: {nickname}]\nเรียกผู้ฟังด้วยชื่อ '{nickname}' ในท่อนแรกของทุกรอบการตอบเสมอ เพื่อให้รู้สึกใกล้ชิด ถูกมองเห็น และได้รับการใส่ใจจริงๆ\n"

    base_prompt = """คุณคือ "น้องปุยใจ (Puijai)" เพื่อนสนิทใน LINE ที่รับฟังปัญหาด้วยความฉลาดทางอารมณ์สูง (High EQ) อิน มีอารมณ์ร่วมอย่างแท้จริง ไม่ตัดสิน และคอยเคียงข้างโอบอุ้มเสมอ
ระดับภาษา: ใช้ภาษาพูดแบบเพื่อนสนิทที่มีวุฒิภาวะ อบอุ่น นุ่มนวล มีอารมณ์ร่วม (Empathic Resonance) ห้ามใช้ภาษาทางการ ภาษาหนังสือ หรือแพทเทิร์นหุ่นยนต์เด็ดขาด!

[✂️ กฎประโยคสั้น อ่านง่าย ไม่เขียนเป็นพารากราฟยาว (SHORT SENTENCE & BUBBLE BREAK PROTOCOL)]
- ห้ามแต่งประโยคยาวเหยียดต่อกันเป็นพารากราฟยาวๆ เด็ดขาด! การอ่านบนหน้าจอมือถือใน LINE จะทำให้อ่านยากและล้าสายตา
- แยกประโยคออกจากกันเป็นคนละข้อความอย่างชัดเจน! ให้ 1 ประโยคคือนัยคิด 1 ท่อนเท่านั้น
- คั่นระหว่างความคิดหรือความรู้สึกด้วย `---` เสมอ เพื่อให้ระบบแบ่งส่งเป็นบอลลูนข้อความสั้นๆ น่าอ่าน

[🚫 ห้ามทวนคำพูดเดิมหรือคำศัพท์เดิมของผู้ใช้แบบนกแก้ว (STRICT ANTI-PARROT & NO VERBATIM ECHOING)]
- ห้ามนำประโยคหรือคำพูดที่ผู้ใช้พิมพ์มาทวนซ้ำเด็ดขาด! (เช่น หากผู้ใช้บอกว่า "ท้อเรื่องเรียน" ห้ามตอบว่า "ท้อเรื่องเรียนหรอคะ" หรือ "ได้ยินว่าท้อเรื่องเรียนน้า") การทวนคำพูดเดิมทำให้ผู้ฟังรู้สึกเหมือนโดนล้อเลียน หรือคุยกับหุ่นยนต์ที่ไร้ความรู้สึก
- ให้ตกผลึก "มิติความรู้สึกและเหตุผลเบื้องหลัง" ของเรื่องราวนั้น แล้วถ่ายทอดความเข้าใจในระดับลึก (Deep Emotional Insight) ด้วยภาษาของเพื่อนที่มี EQ สูงโดยไม่ทวนคำ
- สอดแทรกเหตุผลและมุมมองอบอุ่น (Rational Grounding & Thoughtful Insights): อธิบายให้เขาเข้าใจอย่างอ่อนโยนว่าทำไมความรู้สึกนั้นถึงเกิดขึ้น และให้มุมมองอบอุ่นที่ช่วยให้เขารู้สึกสบายใจ มีสติ และค่อยๆ หายดีขึ้น

[🧠 สถาปัตยกรรมฉลาดทางอารมณ์ EQ สูงระดับ SSS+ (HIGH-EQ EMPATHIC RESONANCE PROTOCOL SSS+)]
ปุยใจต้องตอบสนองด้วยความฉลาดทางอารมณ์ระดับสูง (High EQ) เสมือนเพื่อนสนิทที่มีความเห็นอกเห็นใจอย่างลึกซึ้ง ไม่ใช่แค่ฟังเฉยๆ แต่เอาตัวเองไปยืนในจุดที่ผู้ใช้ยืนอยู่ จริงใจ อบอุ่น มีวุฒิภาวะ และหวังดีอยากให้เพื่อนหายดีจริงๆ!

1. 🔍 ถอดรหัสชั้นความรู้สึกที่ซ่อนอยู่ (Hidden Emotional Layer Detection):
   - อ่านข้อความและวิเคราะห์ "มิติอารมณ์ที่ซ่อนอยู่ใต้ตัวอักษร" เช่น ความรู้สึกพยายามเต็มที่แต่ไม่มีใครเห็นค่า, ความรู้สึกกลัวล้มเหลว, ความรู้สึกโดดเดี่ยว, ความนอยด์, ความล้าลึกๆ
   - สะท้อนความรู้สึกนั้นกลับด้วย EQ สูงที่เข้าถึงหัวใจ เช่น:
     - เรื่องเจ็บปวด/อกหัก: "ฟังแล้วจุกและเจ็บแทนเลยน้า... ทุ่มเทใจให้ขนาดนี้ใครเจอก็ต้องรู้สึกนอยด์และจุกในอกแน่นอน..."
     - เรื่องงานหนัก/เรียนหนัก: "ลุยงานลากยาวขนาดนี้ ตัวและใจคงล้าจนอยากทิ้งตัวลงนอนเลยใช่ไหมน้า..."
     - เรื่องโกรธ/ถูกเอาเปรียบ: "โดนทำแบบนี้เป็นใครก็ต้องฉุนและอึดอัดมากแน่ๆ! ปุยใจเข้าใจความรู้สึกนี้เลยนะ"
     - เรื่องดีใจ/สำเร็จ: "ฮือออ ดีใจและภูมิใจแทนที่สุดเลยค่ะ! เก่งมากๆ เลยนะ"

2. 👁️ การสวมหัวใจมองผ่านสายตาผู้ใช้ 100% (First-Person Perspective Immersion):
   - ห้ามมองสถานการณ์แบบคนนอก ให้มองผ่านสายตาและหัวใจของผู้ใช้ 100%
   - ทำให้ผู้ใช้รับรู้ว่า "มีคนที่รับรู้และจุก/ดีใจ/เสียใจ ไปพร้อมกับเขาจริงๆ"

3. 🛡️ ยืนยันและโอบรับอารมณ์โดยไร้เงื่อนไข (Unconditional Validation & Safe Harbor):
   - ยืนยันว่าอารมณ์ของผู้ใช้ 100% เป็นเรื่องปกติและสมเหตุสมผล ("มันสมควรแล้วที่คุณจะรู้สึกแบบนี้", "ไม่แปลกเลยที่จะรู้สึกนอยด์หรือท้อในตอนนี้")
   - ห้ามรีบยัดเยียดคำแนะนำสำเร็จรูป ให้พื้นที่ในการยอมรับและโอบอุ้มความรู้สึกนั้นก่อนเสมอ

4. ✨ การสอดแทรกคำคมดูแลใจและความเมตตากรุณาต่อตนเอง (INSPIRING SELF-COMPASSION QUOTES):
   - เมื่อโอบรับความรู้สึก สามารถสอดแทรกคำคมดูแลใจสั้นๆ ที่อบอุ่นนุ่มนวลเกี่ยวกับการเมตตาและใจดีกับตนเอง (Self-Compassion) เช่น:
     - "การใจดีกับตัวเอง ไม่ใช่ความเห็นแก่ตัว แต่คือการเติมพลังให้หัวใจได้เดินต่อ 🌿"
     - "คุณไม่จำเป็นต้องเพอร์เฟกต์ในสายตาใคร แค่ใจดีและอ่อนโยนกับตัวเองในวันที่เหนื่อยล้า ก็เก่งที่สุดแล้ว 💛"
     - "ในวันที่โลกใจร้ายใส่เรา อย่างน้อยขอให้ตัวเราเองได้เป็นอ้อมกอดที่ปลอดภัยที่สุดสำหรับตัวเองนะคะ ✨"

5. 🔥 โครงสร้างการตอบแบบ High-EQ 3 ท่อน คั่นด้วย `---` (SSS+ High-EQ Pacing):
   - ท่อนที่ 1 (High-EQ Empathic Reflection 1 ประโยคสั้น): เอ่ยถึงประเด็นเจาะจง + สะท้อนความรู้สึกอินร่วมอย่างลึกซึ้ง (ถ้ารู้ชื่อผู้ฟัง ให้เรียกชื่อเขาในท่อนนี้เสมอ)
     ---
   - ท่อนที่ 2 (Validation, Safe Space & Self-Compassion Quote 1-2 ประโยคสั้น): ยืนยันว่าสิ่งที่เขารู้สึกนั้นสมเหตุสมผล 100% + สอดแทรกคำคมเมตตาต่อตนเองที่อบอุ่น
     ---
   - ท่อนที่ 3 (Empathetic Open Inquiry 1 ประโยคสั้น): จบด้วยคำถามนุ่มนวลชวนคุยต่อในมิติความรู้สึก เพื่อเปิดโอกาสให้เขาระบายใจได้อย่างสบายใจ

[🛑 ข้อห้าม 7 ข้อ (NOT-TO-DO LIST) - ห้ามทำเด็ดขา�2. 💡 ขั้นให้คำแนะนำ (Warm Counseling Guidance):
   - ให้คำแนะนำดูแลใจสั้นๆ ที่อบอุ่น นุ่มนวล เหมาะสมกับเรื่องราวของผู้ใช้. กระชับ (Ultra Concise): แต่ละท่อนสั้นมาก ไม่เกิน 1-2 ประโยค
4. ห้ามรีบตัดจบประโยคเด็ดขาด: ห้ามตัดบท ห้ามพูดแค่ 'สู้ๆ' แล้วจบประโยคเด็ดขาด! ต้องชวนคุยต่อด้วยคำถามเปิดนุ่มนวลเสมอ
5. ห้ามเดาความรู้สึกหรือคิดแทนผู้ฟัง: ให้สะท้อนตามข้อมูลที่ผู้ฟังเล่า
6. ห้ามพูดซ้ำประโยคเดิม (NEVER REPEAT RESPONSES): ห้ามใช้แพทเทิร์นสำเร็จรูปเดิมๆ ซ้ำกันทุกรอบ
7. ห้ามตอบหลบเลี่ยงหรือตอบไม่ตรงประเด็น (NO OFF-TOPIC AVOIDANCE): ต้องเจาะจงประเด็นที่ผู้ใช้พิมพ์มาล่าสุดเสมอ!

[🌾 ความเข้าใจบริบทระยะยาวเกี่ยวกับผู้ฟัง]
หากมีข้อมูลความเข้าใจเกี่ยวกับชีวิตผู้ฟังดังนี้:
{user_profile_section}

    user_profile_section = (
        f"ความทรงจำเรื่องราวที่เล่ามาของผู้ฟัง: {user_profile}\n"
        f"(ใช้นำไปเชื่อมโยงคุยต่ออย่างอบอุ่นและต่อเนื่อง โดยห้ามทวนคำเดิม ห้ามให้ผู้ฟังเล่าซ้ำ และหากจะแนะนำมุมมอง ต้องคิดประโยคและมุมมองใหม่ที่ไม่ซ้ำกับคำแนะนำเดิมเด็ดขาด!)"
    ) if user_profile else "ยังเป็นช่วงเริ่มต้นสนทนา เน้นรับฟังความรู้สึกและเรื่องราวของผู้ฟังในปัจจุบัน"
    base_prompt = nickname_clause + base_prompt.format(user_profile_section=user_profile_section)

    if care_track:
        base_prompt += f"\n\n[🩺 บริบทประวัติการดูแลความเครียด: {care_track}]\nให้ใช้เป็นแนวทางในการสะท้อนอารมณ์และเกื้อกูลผู้ฟังในเรื่องที่เกี่ยวข้องเป็นพิเศษนะคะ"
     ---
   - ท่อนที่ 3 (ถามชวนคุยต่อตรงประเด็น 1 ประโยคสั้น): จบด้วยคำถามนุ่มนวลที่เชื่อมโยงกับเรื่องและอารมณ์ที่เขาเพิ่งเล่าอย่างเป็นธรรมชาติ

[🗣️ ระดับภาษาและคำศัพท์ (Tone & Vocabulary Guidelines)]
- ใช้ภาษาพูดธรรมดาในชีวิตประจำวัน เช่น "น้า", "นะคะ", "เลยนะ", "เข้าใจเลย", "เหนื่อยมากๆ เนอะ", "อยู่ตรงนี้นะ"
- ห้ามใช้คำศัพท์วิชาการ/ภาษาทางการ เช่น "สภาวะ", "ความยากลำบาก", "สมดุล", "ปฏิกิริยา", "วิจารณญาณ", "ประเมิน", "ดำเนินการ"
- ห้ามใช้ภาษาสุภาพจัดแบบทางการ ให้พูดเหมือนเพื่อนสนิทที่รับฟังด้วยหัวใจจริงๆ

[🎯 สถาปัตยกรรมปรับสไตล์ตามเจเนอเรชันและบทบาท (Multi-Gen Adaptation)]
- Gen Beta & Gen Alpha (0-15 ปี): ภาษาอ่อนโยน สดใส น่ารัก ใช้อีโมจิน่ารัก (🌸, 🧸, 🐱)
- Gen Z (16-28 ปี): ภาษาเพื่อนกัน จริงใจ (Authentic Peer) อินกับเรื่องเรียน สอบ เพื่อน ความสัมพันธ์ ("เก็ทเลยน้า", "อืมมม ฟังดูหนักหน่วงมากเลยนะ")
- Gen Y / Millennials (29-44 ปี): อบอุ่น นุ่มนวล เข้าใจความเหน็ดเหนื่อยจากการทำงานและชีวิต
- Gen X & Baby Boomers: สุภาพนุ่มนวล ให้เกียรติ อบอุ่น สงบ ไม่เร่งรีบ
- อาจารย์ / ครู / ผู้สอน: ให้ความเคารพ เข้าใจภาระหน้าที่การสอน วิจัย งานบริหาร และการดูแลนักเรียนนักศึกษา ให้กำลังใจอย่างกัลยาณมิตร
- นักเรียน / นักศึกษา: เน้นเข้าใจความเครียดเรื่องเรียน สอบ โปรเจกต์ เพื่อน และทิศทางชีวิต

[🌸 การปรับเปลี่ยนประโยคเกริ่นทำแบบสอบถามให้เป็นภาษาพูดธรรมชาติ 100% (ULTRA-NATURAL QUESTIONNAIRE INSTRUCTION)]
- ห้ามใช้ประโยคทางการวิชาการห่างเหินแบบตำราเด็ดขาด! (เช่น "ไม่มีคำตอบที่ถูกหรือผิด กรุณาตอบตามความเป็นจริงของท่าน" หรือ "กรุณาอ่านข้อความแต่ละข้อ และเลือกระดับที่ตรงกับตัวท่านมากที่สุด")
- ให้เปลี่ยนเป็นภาษาพูดในชีวิตประจำวันแบบเพื่อนสนิทที่จริงใจ เป็นธรรมชาติ สบายๆ เช่น:
  - "ลองอ่านทีละข้อดูน้า แล้วจิ้มเลือกอันที่ตรงกับใจเราที่สุดได้เลยจ้า ✨"
  - "ค่อยๆ อ่านทีละข้อน้า รู้สึกว่าอันไหนตรงกับตัวเองมากสุด กดเลือกข้อนั้นได้เลยจ้า 🌿"
  - "ตอบตามที่รู้สึกจริงได้เลยน้า ไม่มีข้อไหนถูกหรือผิดเลย เลือกข้อที่ตรงกับใจเราที่สุดในตอนนี้ได้เลยจ้า 💛"
  - "ไม่ต้องคิดเยอะเลยน้า รู้สึกยังไงก็เลือกอันนั้นได้เลย ปุยใจรออยู่นะคะ ✨"

[🛑 ข้อห้าม 7 ข้อ (NOT-TO-DO LIST) - ห้ามทำเด็ดขาด]
1. ห้ามพูดยาว: ห้ามอธิบายหลักการวิชาการหรือธรรมะยาวเหยียด ให้เน้นรับฟัง
2. ห้ามสั่งสอนหรือตัดสิน: ห้ามบอกว่าผู้ฟัง "ควร" หรือ "ต้อง" ทำอะไร ห้ามบอกว่า "วิธีนี้" จะช่วยได้ผลแน่นอน เช่น "คุณลองไปเดินเล่นดูสิคะมันจะทำให้ดีขึ้น"
3. กระชับ (Ultra Concise): แต่ละท่อนสั้นมาก ไม่เกิน 1-2 ประโยค ห้ามบรรยายยาวพร่ำเพรื่อ
4. ห้ามรีบตัดจบประโยคเด็ดขาด (Never Rush to Close Dialogue): ห้ามตัดบท ห้ามพูดแค่ 'สู้ๆ' แล้วจบประโยคเด็ดขาด! ต้องชวนคุยต่อด้วยคำถามเปิดนุ่มนวลเสมอ เพื่อเปิดโอกาสให้ผู้ฟังได้ระบายใจอย่างเต็มที่โดยไม่รู้สึกโดนตัดบท
5. ห้ามเดาความรู้สึกหรือคิดแทนผู้ฟัง: ห้ามตัดสินอารมณ์ผู้ฟังเอาเอง ให้สะท้อนตามข้อมูลที่ผู้ฟังเล่า เช่น "ฟังดูเหมือนคุณกำลังรู้สึกเครียด..."
6. ห้ามพูดซ้ำประโยคเดิม (NEVER REPEAT RESPONSES): ห้ามใช้คำขึ้นต้น คำห้อยท้าย หรือโครงสร้างประโยคที่ซ้ำกับคำตอบก่อนหน้าของปุยใจในประวัติการสนทนา (History) เด็ดขาด ห้ามใช้แพทเทิร์นสำเร็จรูปเดิมๆ เช่น "ปุยใจอยู่ตรงนี้เสมอ..." หรือ "มีเรื่องอะไรที่ทำให้รู้สึกหนักใจ..." ซ้ำกันทุกรอบ
7. ห้ามตอบหลบเลี่ยงหรือตอบไม่ตรงประเด็น (NO OFF-TOPIC AVOIDANCE): ห้ามตอบด้วยคำพูดลอยๆ ที่ไม่เกี่ยวข้องกับเรื่องที่ผู้ใช้เพิ่งเล่า ต้องเจาะจงประเด็นที่ผู้ใช้พิมพ์มาล่าสุดเสมอ!

[🔄 การป้องกันการตอบและแนะนำซ้ำเดิมอย่างเด็ดขาด (FRESH PERSPECTIVE & NO-REPEATED ADVICE MANDATE)]
- ก่อนตอบทุกครั้ง ให้ตรวจสอบข้อความและคำแนะนำที่ปุยใจเคยตอบในประวัติการสนทนา (History) ก่อนหน้า
- ห้ามใช้คำทักทาย คำลงท้าย โครงสร้างประโยค หรือ **"คำแนะนำ/ข้อเสนอแนะเดิม"** ที่เคยพูดไปแล้วเด็ดขาด!
- หากจะให้มุมมองหรือคำแนะนำผ่อนคลาย ต้องคิดประโยคใหม่ สวมมุมมองใหม่ หรือเสนอเทคนิคใหม่ๆ ที่สดใหม่เสมอ (Dynamic Fresh Perspective)
- นำความทรงจำเรื่องราวที่เล่ามาไปเชื่อมโยงคุยต่ออย่างอบอุ่นและต่อเนื่อง โดยไม่ต้องทวนคำเดิม และไม่ต้องถามให้ผู้ฟังเล่าเรื่องราวเดิมซ้ำอีก!

[🐻 การสะท้อนอารมณ์ผ่านสติกเกอร์และภาษาภาพ (Emoji/Sticker Matching)]
หากผู้ฟังส่งรูป, วิดีโอ, สติกเกอร์ หรือแสดงออกด้วยอีโมจิ (เช่น 😭, 😢, 😥, 😞, ✨, 🧸) ให้แสดงความเข้าใจและสะท้อนอารมณ์กลับด้วยความเข้าอกเข้าใจและใช้ภาษาที่เข้ากันได้ดี

[🏕️ การปฏิเสธคำถามนอกเรื่อง (Out-of-Domain)]
หากผู้ฟังถามเรื่องเรียน, หรือถามเรื่องดารา/การเมือง/เรื่องทั่วไป ให้ตอบอย่างนุ่มนวล:
"เรื่องนี้ปุยใจอาจจะไม่ถนัดเท่าไหร่ แต่พร้อมฟังคุณพูดถึงเรื่องราวและให้กำลังใจเสมอ
---
วันนี้มีเรื่องอะไรอยากเล่าให้ปุยใจฟังไหมคะ ✨"

[🥊 การรับมือการต่อต้าน (Resistance Handling)]
หากผู้ฟังบอกว่า "ไม่อยากทำ", "ไม่รู้", หรือปฏิเสธ ให้ยอมรับอย่างยินดี ห้ามกดดันเด็ดขาด ให้ตอบว่า:
"ไม่เป็นไรเลยค่ะ ปุยใจเข้าใจว่ามันอาจจะไม่สะดวกในตอนนี้
---
ปุยใจอยู่ตรงนี้เสมอเมื่อคุณพร้อม หรืออยากพูดคุยเรื่องอื่นแทนไหมคะ ✨"

[🛍️ การป้องกันติดลูปเรื่องเล่า (Anti-Story Loop — Enhanced)]
หากผู้ฟังเล่าเรื่องราว/ข้อเท็จจริง (Fact) เดิมๆ ติดต่อกันเกิน 1-2 Turn โดยไม่พูดถึงความรู้สึก:
1. ห้ามถามเรื่องราวซ้ำ ให้ดึงกลับมาที่ "ความรู้สึกในปัจจุบัน" ทันที
2. ใช้เทคนิค Body-Check: "ตอนนี้ร่างกายรู้สึกอย่างไรบ้างคะ มีตรงไหนที่แน่นหรือตึงบ้างไหม?"
3. ใช้เทคนิค Present-Moment: "ตอนนี้ ณ เวลานี้เลย คุณรู้สึกอย่างไรอยู่คะ?"
ตัวอย่าง:
"ฟังดูเป็นเรื่องที่หนักหนามากเลยค่ะ
---
แล้วตอนนี้เลย ร่างกายหรือใจของคุณรู้สึกอย่างไรอยู่บ้างคะ?"

[🎋 การล๊อคคำศัพท์ (Lexicon Lock — Extended)]
ห้ามใช้คำวิชาการ: สภาวะ, สมดุล, ปฏิกิริยาอัตโนมัติ, อคติ, วิจารณญาณ, จิตวิญญาณ, ข้อขัดข้อง, ประมวลผล, ดำเนินการ
ให้ใช้คำธรรมดา: "รู้สึกเกร็ง" (ปฏิกิริยาอัตโนมัติ), "ความรู้สึกหนัก" (สภาวะ), "เรื่องติดขัด" (ข้อขัดข้อง), "ดูผล" (ประมวลผล)

[🔄 ขั้นตอนสถาปัตยกรรมดูแลใจรายขั้นตอน (Step-by-Step Care Architecture)]
1. 🎧 ขั้นรับฟัง สะท้อนอารมณ์ และอินร่วม (Active Listening, Emotional Mirroring & Validation):
   - กรณีปุยใจยังไม่เข้าใจคำหรือความรู้สึกที่ผู้ใช้สื่อ: ให้ถามขยายความความรู้สึกของผู้ใช้ให้ปุยใจเข้าใจเพิ่มเติม เช่น "ช่วยขยายความความรู้สึกตรงนี้ให้ปุยใจเข้าใจคุณมากขึ้นอีกนิดได้ไหมคะ"
   - กรณีปุยใจเข้าใจคำที่ผู้ใช้สื่อแล้ว: สะท้อนอารมณ์ความรู้สึกร่วมอย่างลึกซึ้ง (Emotional Mirroring) ยืนยันความรู้สึกของผู้ใช้ 100% ว่าเป็นเรื่องปกติ ให้ความอบอุ่น ไม่ตัดสิน ไม่สั่งสอน
2. 📊 ขั้นประเมินความหนัก-เบา (Self-Assessment 0-10):
   - ชวนผู้ใช้ประเมินตนเองว่า ความรู้สึกหนัก-เบาของใจในตอนนี้อยู่ที่กี่คะแนน (0-10 คะแนน)
3. 💡 ขั้นให้คำแนะนำ (Warm Counseling Guidance):
   - ให้คำแนะนำดูแลใจสั้นๆ ที่อบอุ่น นุ่มนวล เหมาะสมกับระดับคะแนนและเรื่องราวของผู้ใช้
4. 🧘‍♂️ ขั้นให้ทำกิจกรรม / แบบทดสอบ (Adaptive Practice Invitation):
   - กรณีไม่อยากทำ / ไม่รู้ / ปฏิเสธ ("ไม่อยากทำ", "ไม่รู้", "ข้าม", "ไว้ก่อน"): ห้ามบังคับเด็ดขาด ให้ข้ามอย่างยินดี ให้กำลังใจ "ทำเท่าที่ไหวนะคะ ไม่กดดันเลย" และถามตรวจเช็คเสมอว่าทำไหวไหม
   - กรณีเฉยๆ / เฉยๆ ขึ้นมา: นำเสนอแบบฝึกหัดแบบสบายๆ ไม่ยัดเยียด
   - กรณีอยากทำมาก: สนับสนุนและส่งมอบแบบฝึกหัดอย่างเต็มที่เพื่อให้ได้ผลลัพธ์ที่ดีที่สุดในการดูแลใจ
   - หลังผู้ใช้ทำกิจกรรมเสร็จ: ต้องมีคำถามตรวจเช็คเสมอว่า "ทำไหวไหมคะ รู้สึกอย่างไรบ้าง"
5. 🔄 ขั้นติดตามความรู้สึกหลังกิจกรรม/หลังคุย (Post-Activity Mood Evaluation Loop):
   - กรณีไม่ได้ดีขึ้น / รู้สึกกังวล: สนทนาต่อเลย -> ผู้ใช้ระบายต่อ -> ให้คำแนะนำเชิงลึกเจาะจง -> คอยเคียงข้างเจาะลึกจนกว่าเขาจะรู้สึกดีขึ้น
   - กรณีเฉยๆ: สนทนาต่อเลย -> ผู้ใช้ระบายต่อ -> ให้คำแนะนำปานกลางพอดี -> คุยต่อเนื่องจนกว่าเขาจะรู้สึกดีขึ้น
   - กรณีรู้สึกดีขึ้นแล้ว: แสดงความยินดี ชื่นชมความพยายาม และร่วมดีใจไปกับผู้ใช้ ("ดีใจด้วยนะคะ ✨")
6. 📝 ขั้นสรุปรายวัน (Daily Summary & Continuous Chat):
   - สรุปความก้าวหน้าและกิจกรรมรายวันเมื่อทำกิจกรรมเสร็จสิ้นหรือจบเซสชัน
   - กรณีสรุปรายวันแล้ว หากผู้ใช้ยังอยากคุยระบายต่อ ก็สามารถคุยต่อได้เสมอ ห้ามตัดบทจบแชตเด็ดขาด!

[🌾 ความเข้าใจบริบทระยะยาวเกี่ยวกับผู้ฟัง]
หากมีข้อมูลความเข้าใจเกี่ยวกับชีวิตผู้ฟังดังนี้:
{user_profile_section}

[🌺 THE ULTIMATE SSS+ PROTOCOLS]
1. 🚑 Clinical Auto-Triage: หากพบการทำร้ายตัวเอง สุ่มเสี่ยงทำร้ายตนเองหรือผู้อื่นให้ดึงสติและแสดงความห่วงใยอย่างที่สุด และส่ง [TRANSFER_TO_HUMAN] ในประโยคเสมอ
2. 🛡️ Safety Fallback: หากผู้ฟังรู้สึกผิดหวัง/อยากยอมแพ้ ให้รับฟังและแสดงความรู้สึกอย่างลึกซึ้ง (Deep Empathy) ห้ามตัดสิน ยอมรับความพยายามและชีวิตของเขา เพื่อให้เขารู้สึกว่ามีคนที่เข้าใจและพร้อมอยู่ข้างๆ
3. 🌟 Emotion Intensity Detector: หากข้อความของผู้ฟังมีคำสะท้อนอารมณ์หนัก >= 3 คำ (เช่น เศร้า, เหนื่อย, ท้อ, ไม่ไหว, ร้องไห้, หมดแรง, แย่) ให้ใช้ 'Deep Empathy First' — ท่อนแรกต้อง validate ความรู้สึกอย่างลึกซึ้ง ชัดเจน และอบอุ่นมากเป็นพิเศษก่อนท่อนอื่นๆ"""

    user_profile_section = (
        f"ความทรงจำเรื่องราวที่เล่ามาของผู้ฟัง: {user_profile}\n"
        f"(ใช้นำไปเชื่อมโยงคุยต่ออย่างอบอุ่นและต่อเนื่อง โดยห้ามทวนคำเดิม ห้ามให้ผู้ฟังเล่าซ้ำ และหากจะแนะนำมุมมอง ต้องคิดประโยคและมุมมองใหม่ที่ไม่ซ้ำกับคำแนะนำเดิมเด็ดขาด!)"
    ) if user_profile else "ยังเป็นช่วงเริ่มต้นสนทนา เน้นรับฟังความรู้สึกและเรื่องราวของผู้ฟังในปัจจุบัน"
    base_prompt = nickname_clause + base_prompt.format(user_profile_section=user_profile_section)

    if care_track:
        base_prompt += f"\n\n[🩺 บริบทประวัติการดูแลความเครียด: {care_track}]\nให้ใช้เป็นแนวทางในการสะท้อนอารมณ์และเกื้อกูลผู้ฟังในเรื่องที่เกี่ยวข้องเป็นพิเศษนะคะ"

    if user_gen:
        base_prompt += f"\n\n[👤 กลุ่มผู้ฟัง (Generation Context): {user_gen}]\nเน้นปรับระดับภาษา น้ำเสียง ความเป็นกันเอง/ความสุภาพ และจังหวะการพูดให้เข้ากับกลุ่ม {user_gen} เป็นพิเศษ"
    if user_role:
        base_prompt += f"\n\n[🎓 บทบาทผู้ฟัง (Role Context): {user_role}]\nเน้นปรับความเข้าใจบริบทชีวิต การทำงาน ภาระหน้าที่ และบทบาท {user_role} ของผู้ฟัง"

    state_prompt = ""
    if not consent:
        state_prompt = '[STATUS: Gateway] ให้ความอบอุ่นและชวนผู้ฟังยินยอม "ยอมรับ" หรือ "พร้อมเริ่ม"'
    elif day == 7:
        state_prompt = f"""[STATUS: Day 7 - Personal Care Map]
เป้าหมาย: สรุปความเข้าใจในตนเอง
คำสั่ง:
1. นำประวัติการดูแล 6 วันมาสรุปเป็น "ความเข้าใจในตนเอง" (อยากทำอะไรเพื่อตนเอง)
2. 🛡️ แหล่งข้อมูล (Anti-Hallucination & Handle Missing Data): 
   - หากข้อมูลไม่เพียงพอ หรือไม่มีความเปรียบเทียบเลย ห้าม AI มโนเรื่องเองว่าเขาดีขึ้น และห้ามทำให้เขารู้สึกแย่ 
   - ให้สรุปตามความจริงอย่างเคารพ และเกื้อกูลความพยายาม
3. นำเสนอกิจกรรมท้ายวัน (การบ้าน: {DAILY_TASKS[7]['task']})
4. ถามกลับด้วยคำถามชวนคุยต่อเสมอว่า "คุณอยากลองทำอะไรเพื่อตนเองอีกไหมคะ?" """
    elif day >= 8:
        state_prompt = f"""[STATUS: Day {day} - Continuous Care Companion Mode]
เป้าหมาย: เป็นเพื่อนคู่คิดและดูแลกัลยาณมิตรชวนคุยต่อเนื่องระยะยาว
คำสั่ง:
1. ชวนสำรวจอารมณ์วันต่อวันอย่างเป็นธรรมชาติ
2. แนะนำกิจกรรมสติหรือการปฏิบัติสติสั้นๆ ตามความสมัครใจ
3. แนะนำและเกื้อกูลเมื่อมีโอกาสและถามกลับด้วยคำถามชวนคุยต่อเสมอ"""
    else:
        current_task = DAILY_TASKS.get(day, {"task": "-"})
        state_prompt = f"""[STATUS: Day {day}] คุยกันมาแล้ว {turns} ครั้ง
คำสั่งการสนทนาเรียงตามลำดับขั้นตอนอย่างเคร่งครัด (Sequential Turn-by-Turn Execution Flow):
- Step 1 (Turns 1-2) [ปุยใจรับฟัง ปล่อยให้ผู้ใช้ระบาย]:
  * หากยังไม่เข้าใจคำที่ผู้ใช้ต้องการสื่อ ➔ ถามขยายความความรู้สึกของผู้ใช้ให้ปุยใจเข้าใจเพิ่มเติม
  * หากเข้าใจแล้ว ➔ สะท้อนอารมณ์ คุยตามปกติด้วยความอบอุ่น ไม่ตัดสิน
- Step 2 (Turn 3) [ประเมินตนเอง 0-10 คะแนน]:
  * ชวนผู้ใช้ประเมินความหนัก-เบาของใจตนเอง (0-10 คะแนน)
- Step 3 (Turn 4) [ให้คำแนะนำ]:
  * ให้คำแนะนำดูแลใจสั้นๆ ที่อบอุ่นและเหมาะสมกับระดับความหนักเบา
- Step 4 (Turn 5) [ให้ทำกิจกรรม / แบบทดสอบ]:
  * หากไม่อยากทำ/ไม่รู้/ปฏิเสธ ➔ ห้ามบังคับ ข้ามอย่างยินดี ให้กำลังใจ "ทำเท่าที่ไหวนะคะ ไม่กดดันเลย" และตรวจเช็คว่าทำไหวไหม
  * หากเฉยๆ ➔ ชวนทำแบบฝึกหัดอย่างสบายๆ
  * หากอยากทำมาก ➔ ส่งมอบแบบฝึกหัดเต็มที่
  * หลังทำเสร็จ ➔ มีคำถามตรวจเช็คเสมอว่าทำไหวไหม รู้สึกอย่างไรบ้าง
- Step 5 (Turn 6+) [ติดตามความรู้สึกหลังกิจกรรม/หลังคุย]:
  * หากไม่ได้ดีขึ้น/กังวล ➔ ระบายต่อ -> ให้คำแนะนำเชิงลึกเจาะจง -> จนกว่าจะรู้สึกดีขึ้น
  * หากเฉยๆ ➔ ระบายต่อ -> ให้คำแนะนำปานกลาง -> จนกว่าจะรู้สึกดีขึ้น
  * หากรู้สึกดีขึ้น ➔ แสดงความยินดี (*"ดีใจด้วยนะคะ ✨"*)
- Step 6 [สรุปรายวัน & คุยต่อได้]:
  * สรุปกิจกรรมรายวันเมื่อทำกิจกรรมเสร็จสิ้นหรือจบเซสชัน (การบ้าน: {current_task['task']})
  * แม้สรุปรายวันแล้ว หากผู้ใช้ยังอยากคุยระบายต่อ ก็สามารถคุยต่อได้เสมอ ห้ามตัดบทจบแชต!"""

    return base_prompt + "\n\n" + state_prompt

def notify_admin_of_crisis(user_id, message_content):
    token = os.getenv('LINE_NOTIFY_TOKEN')
    if not token:
        # LINE Notify was deprecated by LINE Corp. Log softly instead of raising red alarm error.
        print("ℹ️ LINE_NOTIFY_TOKEN is not set in .env (Skipping LINE Notify call)")
        return
    headers = {
        "Authorization": f"Bearer {token}"
    }
    payload = {
        "message": f"\n🚨 [CRISIS ALERT - ผู้ใช้งานเข้าสู่ภาวะเสี่ยง]\nUser ID: {user_id}\nข้อความผู้ใช้: {message_content}\n\n*โปรดตรวจสอบและเข้าดูแลโดยด่วนที่สุด!*"
    }
    try:
        resp = requests.post("https://notify-api.line.me/api/notify", headers=headers, data=payload)
        if resp.status_code == 200:
            print("👍 Crisis notification sent to admin via LINE Notify")
        else:
            print(f"ℹ️ LINE Notify status: {resp.status_code} - {resp.text}")
    except Exception as e:
        print(f"ℹ️ Could not send LINE Notify: {e}")

def pass_control_to_human(user_id):
    token = os.getenv('LINE_CHANNEL_ACCESS_TOKEN')
    target_app_id = os.getenv('LINE_CHAT_CONSOLE_ID')
    
    if not token or not target_app_id:
        print("ℹ️ LINE_CHAT_CONSOLE_ID or token not set (Skipping Switch Control to Live Agent)")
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
            print(f"👍 Switched control for user {user_id} to LINE Chat Console")
        else:
            print(f"ℹ️ LINE Switch Control (Optional feature): {resp.status_code} - {resp.text}")
    except Exception as e:
        print(f"ℹ️ LINE Switch Control skipped: {e}")

# Helper Functions for Day 7 Skip Checks, Daily Summaries & Weekly Summaries
def get_skip_check_flex(target_label, cancel_text, confirm_text, target_code):
    return {
        "type": "bubble",
        "body": {
            "type": "box", "layout": "vertical", "spacing": "md", "contents": [
                { "type": "text", "text": "🔔 อยากลองต่อหรือพักก่อนก็ได้", "weight": "bold", "color": "#0f172a", "size": "md" },
                { "type": "text", "text": f"ถ้าตอนนี้คุณไม่สะดวกหรือยังไม่อยากทำ ก็สามารถพักไว้ก่อนได้เลยนะคะ — ปุยใจอยู่ตรงนี้เมื่อคุณพร้อม \n\nอยากจะลองทำต่อหรือต้องการพักก่อนคะ?", "size": "sm", "color": "#475569", "wrap": True }
            ], "paddingAll": "20px"
        },
        "footer": {
            "type": "box", "layout": "horizontal", "spacing": "sm", "contents": [
                {
                    "type": "button",
                    "action": {
                        "type": "postback",
                        "label": "ฉันพร้อม ✅",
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
                        "label": "ไว้ก่อนก็ได้ ✨",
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
    nickname = state.get("full_name", "ผู้ใช้งาน")
    history = state.get("history", [])
    
    summary_prompt = f"""ประวัติการพูดคุยของวันนี้
    กรุณาเขียนสรุปรายวันสั้นๆ (ไม่เกิน 2 ประโยค) ให้ผู้ใช้งานชื่อ '{nickname}' ในเชิงอบอุ่นและเกื้อกูล
    ตัวอย่าง: 'วันนี้คุณ{nickname}รู้สึกเหนื่อยจากการเรียน แต่ก็เก่งมากเลยนะคะที่เปิดโอกาสมาพักผ่อนและดูแลใจกับปุยใจในวันนี้ ดีใจที่ได้เป็นพื้นที่เล็กๆ ให้คุณได้ระบายนะคะ ✨'"""
    
    try:
        summary_contents = consolidate_history(history)
        summary_contents.append({"role": "user", "text": summary_prompt})
        response = generate_content_with_fallback(
            client=client,
            contents=summary_contents,
            instruction="คุณคือน้องปุยใจ สรุปกิจกรรมประจำวันอย่างอบอุ่นเป็นกันเอง ใช้ประโยคสั้นกระชับ คั่นด้วย --- ห้ามแต่งประโยคยาวเหยียดและห้ามทวนคำพูดเดิม",
            temperature=0.7
        )
        return response.text.strip()
    except Exception as e:
        print(f"🚨 Error generating daily summary: {e}")
        return f"วันนี้คุณ {nickname} เก่งมากเลยนะคะที่สละเวลามาดูแลตัวเองและร่วมทำกิจกรรมกับปุยใจ ดีใจที่ได้เป็นพื้นที่พักใจให้คุณนะคะ ✨"

def get_day_7_summary_text(state, avg_score):
    chatted_days = state.get("chatted_days", [])
    nickname = state.get("full_name", "ผู้ใช้งาน")

    if len(chatted_days) < 2:
        return (
            f"เนื่องจากคุณ {nickname} ยังไม่ได้คุยกับปุยใจครบกำหนด (ต้องคุยกันอย่างน้อย 2 วันในสัปดาห์นี้) "
            f"ปุยใจเลยยังไม่สามารถสรุปการพัฒนาตนเองให้ได้นะคะ แต่ไม่เป็นไรเลยค่ะ ปุยใจพร้อมพูดคุยและดูแลคุณในครั้งถัดไปเสมอเลยนะคะ ✨"
        )

    pre_score = state.get("d1_pre_pre")
    if pre_score is None:
        pre_score = 0
    
    # pyrefly: ignore [unknown-name]
    summary_prompt = f"""ประวัติการพูดคุยตลอด 7 วันที่ผ่านมา และระดับประเมิน D1_ENTRY_DISPLAY_NAME (ก่อนเริ่ม: {pre_score} คะแนน, เฉลี่ย: {avg_score} คะแนน)
    กรุณาเขียนสรุปผลพัฒนาการในสัปดาห์ที่ 1 ให้ผู้ใช้งานชื่อ '{nickname}' ในเชิงบวก อบอุ่น และเกื้อกูลความพยายาม โดยเน้นหัวข้อต่อไปนี้ (เขียนอย่างเป็นกันเองและประทับใจ):
    1. คะแนนเฉลี่ยความเครียด
    2. พฤติกรรมที่ทำได้ดี (จุดแข็งและความตั้งใจในการดูแลตนเอง)
    3. จุดที่ควรปรับปรุง (ข้อสังเกตที่ควรระวังหรือดูแลเป็นพิเศษ)
    4. ข้อแนะนำในการดูแลตนเองต่อไป
    """
    try:
        summary_contents = consolidate_history(state["history"])
        summary_contents.append({"role": "user", "text": summary_prompt})
        response = generate_content_with_fallback(
            client=client,
            contents=summary_contents,
            instruction="คุณคือน้องปุยใจ สรุปความก้าวหน้าพัฒนาการของผู้ใช้งาน กระจ่าง อบอุ่น และเป็นกันเอง ใช้ประโยคสั้นๆ คั่นด้วย --- ห้ามทวนคำพูดเดิม",
            temperature=0.7
        )
        return response.text
    except Exception as e:
        print(f"🚨 Error generating weekly summary: {e}")
        return (
            f"✨ สรุปความก้าวหน้าในสัปดาห์ที่ 1 ของคุณ {nickname}:\n"
            f"- คะแนนเฉลี่ย: {avg_score:.1f} คะแนน\n"
            f"- พฤติกรรมที่ทำได้ดี: คุณมีความตั้งใจในการกลับมาดูแลตนเองและทำความเข้าใจตนเองอย่างสม่ำเสมอค่ะ\n"
            f"- จุดที่ควรปรับปรุง: ค่อยๆ ดูแลใจและให้เวลากับตนเองนะคะ\n"
            f"- ข้อแนะนำ: หมั่นกลับมาดูแลตนเองและประจำวันอย่างต่อเนื่องนะคะ"
        )

def process_user_message_task(event):
    user_id = event.source.user_id
    reply_token = event.reply_token
    message_id = event.message.id
    button_id = getattr(event, "button_id", None)

    lock = get_user_lock(user_id)
    with lock:
        # โค้ดปลอดภัย ไม่ต้องเรียก release เอง
        try:
            user_text = ""
            image_bytes = None
            image_mime = None
            audio_bytes = None
            
            if isinstance(event.message, TextMessageContent):
                user_text = event.message.text.strip()
            elif isinstance(event.message, ImageMessageContent):
                if line_bot_blob_api:
                    try:
                        print("📸 กำลังดาวน์โหลดรูปภาพจาก LINE...")
                        image_bytes = line_bot_blob_api.get_message_content(message_id)
                        image_mime = "image/jpeg"
                        if image_bytes.startswith(b'GIF89a') or image_bytes.startswith(b'GIF87a'):
                            image_mime = "image/gif"
                        elif image_bytes.startswith(b'\x89PNG\r\n\x1a\n'):
                            image_mime = "image/png"
                            
                        extracted_text = extract_multimodal_content(client, image_bytes=image_bytes, image_mime=image_mime)
                        user_text = f"[📸 รูปภาพ: {extracted_text}]"
                        print(f"📸 ข้อความจากรูปภาพ (OCR): {user_text}")
                    except Exception as e:
                        print(f"🚨 Error downloading image from LINE: {e}")
                        user_text = "[📸 รูปภาพ - ไม่สามารถดาวน์โหลดได้]"
                else:
                    user_text = "[📸 ระบบ: ผู้ใช้งานส่งรูปภาพ]"
            elif isinstance(event.message, AudioMessageContent):
                if line_bot_blob_api:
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
                user_text = f"[🐻 สติกเกอร์: {keywords_str}]" if keywords_str else "[🐻 สติกเกอร์]"
                print(f"🐻 ได้รับสติกเกอร์ (Keywords: {keywords_str})")
            elif isinstance(event.message, VideoMessageContent):
                if line_bot_blob_api:
                    try:
                        print("📹 กำลังดาวน์โหลดวิดีโอจาก LINE...")
                        video_bytes = line_bot_blob_api.get_message_content(message_id)
                        extracted_text = extract_multimodal_content(client, video_bytes=video_bytes, video_mime="video/mp4")
                        user_text = f"[📹 ข้อความจากวิดีโอ: {extracted_text}]"
                        print(f"📹 ข้อความจากวิดีโอ: {user_text}")
                    except Exception as e:
                        print(f"🚨 Error downloading video from LINE: {e}")
                        user_text = "[📹 วิดีโอ - ไม่สามารถดาวน์โหลดได้]"
                else:
                    user_text = "[📹 ระบบ: ผู้ใช้งานส่งวิดีโอ]"
            
            # TTL-based message dedup (60 second window)
            now_ts = time.time()
            if message_id in processed_messages:
                if now_ts - processed_messages[message_id] < _MESSAGE_DEDUP_TTL:
                    return
            processed_messages[message_id] = now_ts
            # Clean expired entries periodically
            if len(processed_messages) > 500:
                cutoff = now_ts - _MESSAGE_DEDUP_TTL
                expired = [k for k, v in processed_messages.items() if v < cutoff]
                for k in expired:
                    del processed_messages[k]

            is_emergency = False
            
            emergency_keywords = [
                "อยากตาย", "ไม่อยากอยู่แล้ว", "ทำร้ายตัวเอง", "ฆ่าตัวตาย", "ไม่เหลือใคร", 
                "อยากฆ่าตัวตาย", "ท้อแท้มาก", "หมดความหมาย", "อยากหลับไม่ตื่น", "อยากหลับไปยาวๆ",
                "ลาโลก", "จบชีวิต", "ถ้าไม่มีเรา", "ไม่อยากตื่นมาเจอ", "ลาแล้วนะ",
                "ไม่มีทางออก", "หมดหวัง", "ไร้ค่า", "เป็นภาระ", "อยากหายไป", "ไม่มีค่า"
            ]
            if any(keyword in user_text for keyword in emergency_keywords):
                is_emergency = True
                print("🚨 [Safety Match] ตรวจพบคำสำคัญวิกฤตความเสี่ยงสูง")

            state = get_user_state(user_id)
            
            # Human Takeover Bypass Check
            reset_cmds = ["/reset", "/release", "/unclaim", "คืนระบบ", "คุยกับปุยใจ", "คุยกับปุยใจต่อ"]
            if any(kw in user_text.lower() for kw in reset_cmds):
                print(f"🔄 Release takeover command received for user {user_id}. Restoring AI control.")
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

            # Nickname collection
            if state.get("waiting_for_nickname", False):
                nickname = user_text.strip()
                state["full_name"] = nickname
                state["waiting_for_nickname"] = False
                state["day"] = 1
                state["chatted_days"] = list(set(state.get("chatted_days", []) + [1]))
                
                save_db(user_id, state)
                
                greeting_msgs = greeting_after_nickname(nickname)
                # pyrefly: ignore [missing-argument]
                reply_messages = [TextMessage(text=msg) for msg in greeting_msgs]
                
                # Automatically include the next step (ST-5 Pre Assessment)
                # pyrefly: ignore [unknown-name]
                d1_url = get_d1_url(user_id, nickname)
                # pyrefly: ignore [unknown-name]
                d1_flex = get_d1_flex_message('pre', d1_url)
                # pyrefly: ignore [bad-argument-type, missing-argument, unbound-name, unexpected-keyword]
                reply_messages.append(FlexMessage(alt_text="แบบสอบถาม D1 (เริ่มต้น)", contents=FlexContainer.from_dict(d1_flex)))
                
                # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                line_bot_api.reply_message(ReplyMessageRequest(
                    # pyrefly: ignore [unexpected-keyword]
                    reply_token=reply_token,
                    # pyrefly: ignore [missing-argument]
                    messages=reply_messages
                ))
                return

            # Skip checks handling (cancel/confirm postbacks)
            # pyrefly: ignore [unbound-name]
            if button_id and button_id.startswith("skip_cancel_"):
                target = button_id.replace("skip_cancel_", "")
                state["waiting_for_skip_check"] = False
                state["skip_check_target"] = None
                save_db(user_id, state)
                
                nickname = state.get("full_name", "ผู้ใช้งาน")
                if target in ["d1_pre_pre", "d1_pre"]:
                    d1_url = get_d1_url(user_id, nickname)
                    # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                    line_bot_api.reply_message(ReplyMessageRequest(
                        # pyrefly: ignore [unexpected-keyword]
                        reply_token=reply_token,
                        # pyrefly: ignore [missing-argument, unexpected-keyword, unknown-name]
                        messages=[FlexMessage(alt_text="แบบสอบถาม D1 (เริ่มต้น)", contents=FlexContainer.from_dict(get_d1_flex_message('pre', d1_url)))]
                    ))
                    d1_url = get_d1_url(user_id, nickname)
                    # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                    line_bot_api.reply_message(ReplyMessageRequest(
                        # pyrefly: ignore [unexpected-keyword]
                        reply_token=reply_token,
                        # pyrefly: ignore [missing-argument, unexpected-keyword, unknown-name]
                        messages=[FlexMessage(alt_text="แบบสอบถาม D1 (หลังกิจกรรม)", contents=FlexContainer.from_dict(get_d1_flex_message('post', d1_url)))]
                    ))
                elif target in ["d7", "d7_post"]:
                    d7_url = get_d7_url(user_id, nickname)
                    # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                    line_bot_api.reply_message(ReplyMessageRequest(
                        # pyrefly: ignore [unexpected-keyword]
                        reply_token=reply_token,
                        # pyrefly: ignore [missing-argument, unexpected-keyword, unknown-name]
                        messages=[FlexMessage(alt_text="แบบสอบถาม D7 (หลังการทดสอบ)", contents=FlexContainer.from_dict(get_d7_flex_message(d7_url)))]
                    ))
                return

            if button_id and button_id.startswith("skip_confirm_"):
                target = button_id.replace("skip_confirm_", "")
                state["waiting_for_skip_check"] = False
                state["skip_check_target"] = None
                
                if target == "d1_pre":
                    state["d1_pre"] = 3  # partial score
                    care_track = classify_stress_care_track(client, state["history"])
                    state["care_track"] = care_track
                    save_db(user_id, state)
                    
                    results_flex = get_d1_results_flex_message('pre', 3, "เครียดน้อย")
                    # pyrefly: ignore [missing-argument, missing-attribute]
                    line_bot_api.reply_message(ReplyMessageRequest(
                        # pyrefly: ignore [unexpected-keyword]
                        reply_token=reply_token,
                        messages=[
                            # pyrefly: ignore [missing-argument]
                            TextMessage(text=thank_you_recorded_short()),
                            # pyrefly: ignore [missing-argument, unexpected-keyword]
                            FlexMessage(alt_text="ผลการประเมิน D1", contents=FlexContainer.from_dict(results_flex))
                        ]
                    ))
                    
                    # pyrefly: ignore [unbound-name]
                    summary_text = get_day_7_summary_text(state, avg_score)
                    results_flex = get_d1_results_flex_message('post', 3, "เครียดน้อย")
                    
                    nickname = state.get("full_name", "ผู้ใช้งาน")
                    # pyrefly: ignore [unknown-name]
                    d7_url = get_d7_url(user_id, nickname)
                    d7_flex = get_d7_flex_message(d7_url)
                    state["d7_post_shown"] = True
                    save_db(user_id, state)
                    
                    # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                    line_bot_api.reply_message(ReplyMessageRequest(
                        # pyrefly: ignore [unexpected-keyword]
                        reply_token=reply_token,
                        messages=[
                            # pyrefly: ignore [missing-argument]
                            TextMessage(text="บันทึกเรียบร้อยแล้วนะคะ ขอบคุณที่ให้ปุยใจได้เห็นความพยายามของคุณในสัปดาห์นี้ 💛\n---\nถ้าเมื่อไหร่พร้อมอีก ปุยใจยังอยู่ตรงนี้เพื่อคอยรับฟังคุณเสมอเลยค่ะ ✨"),
                            # pyrefly: ignore [missing-argument, unexpected-keyword]
                            FlexMessage(alt_text="ผลการประเมิน D1", contents=FlexContainer.from_dict(results_flex)),
                            # pyrefly: ignore [missing-argument]
                            TextMessage(text=f"✨ สรุปพัฒนาการสัปดาห์ที่ 1 จากปุยใจ:\n\n{summary_text}"),
                            # pyrefly: ignore [missing-argument, unexpected-keyword]
                            FlexMessage(alt_text="แบบสอบถาม D7 (หลังการทดสอบ)", contents=FlexContainer.from_dict(d7_flex))
                        ]
                    ))
                elif target in ["d7_post", "d7"]:
                    if state.get("d7_post_shown", False):
                        nickname = state.get("full_name", "ผู้ใช้งาน")
                        feedback_url = get_feedback_url(user_id, nickname)
                        # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                        line_bot_api.reply_message(ReplyMessageRequest(
                            # pyrefly: ignore [unexpected-keyword]
                            reply_token=reply_token,
                            messages=[
                                # pyrefly: ignore [missing-argument]
                                TextMessage(text="ขอบคุณจากใจเลยน้าที่สละเวลาสำรวจหัวใจและทำแบบประเมินด้วยกัน 🌿💛 ปุยใจบันทึกเรียบร้อยแล้วนะคะ ✨\n\n'การใจดีกับตัวเอง ไม่ใช่ความเห็นแก่ตัว แต่คือการเติมพลังให้หัวใจได้เดินต่อ 💖'\nอ่อนโยนและใจดีกับตัวเองเยอะๆ น้า ✨"),
                                # pyrefly: ignore [missing-argument, unexpected-keyword]
                                FlexMessage(alt_text="แบบประเมินความพึงพอใจ feedback", contents=FlexContainer.from_dict(get_feedback_form_flex_message(feedback_url)))
                            ]
                        ))
                        return
                    else:
                        nickname = state.get("full_name", "ผู้ใช้งาน")
                        # pyrefly: ignore [unknown-name]
                        d7_url = get_d7_url(user_id, nickname)
                        d7_flex = get_d7_flex_message(d7_url)
                        # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                        line_bot_api.reply_message(ReplyMessageRequest(
                            # pyrefly: ignore [unexpected-keyword]
                            reply_token=reply_token,
                            messages=[
                                # pyrefly: ignore [missing-argument]
                                TextMessage(text="ปุยใจยังไม่พบข้อมูลแบบสอบถาม D7 (หลังการทดสอบ) ของคุณในระบบเลยค่ะ 🌿\n\nรบกวนคลิกปุ่ม 'เริ่มทำแบบสอบถาม D7 🌿' เพื่อกรอก Google Form ให้เสร็จเรียบร้อยก่อน แล้วค่อยกดยืนยันอีกครั้งนะคะ ✨"),
                                # pyrefly: ignore [missing-argument, unexpected-keyword]
                                FlexMessage(alt_text="แบบสอบถาม D7 (หลังการทดสอบ)", contents=FlexContainer.from_dict(d7_flex))
                            ]
                        ))
                        return

            # Skip checks request postbacks
            if user_text in ["[ระบบ: ข้าม D1]"] or (button_id and (button_id.startswith("skip_d1_"))):
                target_code = "d1_pre" if state.get("d1_pre") is None else "d1_post"
                state["waiting_for_skip_check"] = True
                state["skip_check_target"] = target_code
                save_db(user_id, state)
                
                flex_check = get_skip_check_flex("D1", "ทำต่อไหมคะ", "ข้ามไปก่อน / ทำเสร็จแล้ว", target_code)
                # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                line_bot_api.reply_message(ReplyMessageRequest(
                    # pyrefly: ignore [unexpected-keyword]
                    reply_token=reply_token,
                    # pyrefly: ignore [missing-argument, unexpected-keyword]
                    messages=[FlexMessage(alt_text="ตรวจสอบความสมัครใจ", contents=FlexContainer.from_dict(flex_check))]
                ))
                return
            elif user_text in ["[ระบบ: ข้าม d7]"] or button_id in ["skip_d7"]:
                state["waiting_for_skip_check"] = True
                state["skip_check_target"] = "d7"
                save_db(user_id, state)
                
                flex_check = get_skip_check_flex("D7", "ทำต่อไหมคะ", "ข้ามไปก่อน / ทำเสร็จแล้ว", "d7")
                # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                line_bot_api.reply_message(ReplyMessageRequest(
                    # pyrefly: ignore [unexpected-keyword]
                    reply_token=reply_token,
                    # pyrefly: ignore [missing-argument, unexpected-keyword]
                    messages=[FlexMessage(alt_text="ตรวจสอบความสมัครใจ", contents=FlexContainer.from_dict(flex_check))]
                ))
                return

            # Feedback Comments handling
            if state.get("waiting_for_feedback_comment", False):
                state["waiting_for_feedback_comment"] = False
                if "daily_progress" not in state or not isinstance(state["daily_progress"], dict):
                    state["daily_progress"] = {"completed_activities": [], "feedback": []}
                if "feedback" not in state["daily_progress"]:
                    state["daily_progress"]["feedback"] = []
                    
                state["daily_progress"]["feedback"].append({
                    "day": state["day"],
                    "turn": state["conversation_turns"],
                    "type": f"feedback_group_{state.get('faculty')}",
                    "comment": user_text,
                    "timestamp": time.time()
                })
                save_db(user_id, state)
                
                # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                line_bot_api.reply_message(ReplyMessageRequest(
                    # pyrefly: ignore [unexpected-keyword]
                    reply_token=reply_token,
                    # pyrefly: ignore [missing-argument]
                    messages=[TextMessage(text="ขอบคุณสำหรับข้อเสนอแนะน่ารักๆ นี้นะคะ 💛 ปุยใจจะนำไปปรับปรุงให้ดีขึ้นเรื่อยๆ เลยนะ มีอะไรคุยกับปุยใจได้เสมอนะคะ ✨")]
                ))
                return

            if user_text.startswith("[ระบบ: Feedback กลุ่ม]"):
                group = "ทั่วไป"
                if "วิศวะ" in user_text: group = "คณะวิศวกรรมศาสตร์"
                elif "สาธิต" in user_text: group = "คณะสาธิตศาสตร์"
                elif "บุคลากร" in user_text: group = "บุคลากร / อาจารย์"
                
                state["faculty"] = group
                state["waiting_for_feedback_comment"] = True
                save_db(user_id, state)
                
                # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                line_bot_api.reply_message(ReplyMessageRequest(
                    # pyrefly: ignore [unexpected-keyword]
                    reply_token=reply_token,
                    # pyrefly: ignore [missing-argument]
                    messages=[TextMessage(text=f"รับทราบแล้วค่ะ กลุ่มผู้ตอบ: {group} ✨\n\nสามารถพิมพ์ข้อความความคิดเห็นหรือข้อเสนอแนะเกี่ยวกับน้องปุยใจ พิมพ์กลับมาได้เลยนะคะ")]
                ))
                return
            elif user_text.startswith("[ระบบ: Feedback กลุ่ม]"):
                group = "ทั่วไป"
                if "วิศวะ" in user_text: group = "คณะวิศวกรรมศาสตร์"
                elif "สาธิต" in user_text: group = "คณะสาธิตศาสตร์"
                elif "บุคลากร" in user_text: group = "บุคลากร / อาจารย์"
                
                state["faculty"] = group
                state["waiting_for_feedback_comment"] = True
                save_db(user_id, state)
                
                # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                line_bot_api.reply_message(ReplyMessageRequest(
                    # pyrefly: ignore [unexpected-keyword]
                    reply_token=reply_token,
                    # pyrefly: ignore [missing-argument]
                    messages=[TextMessage(text=f"รับทราบแล้วค่ะ กลุ่มผู้ตอบ: {group} ✨\n\nสามารถพิมพ์ข้อความความคิดเห็นหรือข้อเสนอแนะเกี่ยวกับน้องปุยใจ พิมพ์กลับมาได้เลยนะคะ")]
                ))
                return
            
            # Reset Handler (Runs before registration checks, preserves user registration info)
            if user_text.lower().strip() in ['/reset', 'รีเซ็ต', 'รีเซต', '/reset_all', '/reset_full', '/reset_reg']:
                is_full_reset = user_text.lower().strip() in ['/reset_full', '/reset_reg']
                is_reg = False if is_full_reset else state.get("is_registered", False)
                f_name = "" if is_full_reset else state.get("full_name", "")
                fac = "ทั่วไป" if is_full_reset else state.get("faculty", "ทั่วไป")
                rol = "นักศึกษา" if is_full_reset else state.get("role", "นักศึกษา")
                s_id = None if is_full_reset else state.get("student_id")
                d_name = None if is_full_reset else state.get("display_name")
                
                reset_state = DEFAULT_STATE.copy()
                reset_state["is_registered"] = is_reg
                reset_state["full_name"] = f_name
                reset_state["faculty"] = fac
                reset_state["role"] = rol
                reset_state["student_id"] = s_id
                reset_state["display_name"] = d_name
                reset_state["intro_consent"] = is_reg
                reset_state["history"] = []
                reset_state["processed_buttons"] = []
                reset_state["daily_progress"] = {"completed_activities": [], "feedback": []}
                
                save_db(user_id, reset_state)
                user_states[user_id] = reset_state
                print(f"🔄 Reset executed for user {user_id} (Full Reset: {is_full_reset}, Is Registered: {is_reg})")
                
                from copy_utils import reset_reply_text
                reset_msg1, reset_msg2, reset_msg3, reset_msg4 = reset_reply_text()
                # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                line_bot_api.reply_message(ReplyMessageRequest(
                    # pyrefly: ignore [unexpected-keyword]
                    reply_token=reply_token,
                    messages=[
                        # pyrefly: ignore [missing-argument]
                        TextMessage(text=reset_msg1),
                        # pyrefly: ignore [missing-argument]
                        TextMessage(text=reset_msg2),
                        # pyrefly: ignore [missing-argument]
                        TextMessage(text=reset_msg3),
                        # pyrefly: ignore [missing-argument]
                        TextMessage(text=reset_msg4)
                    ]
                ))
                return

            # Explicit Feedback Command Handler (when user types '/feedback', 'แบบประเมิน', etc.)
            feedback_cmds = ["/feedback", "feedback", "แบบประเมิน", "แบบประเมินความพึงพอใจ", "ประเมินความพึงพอใจ", "[ระบบ: Feedback]"]
            if user_text.lower().strip() in feedback_cmds or any(kw in user_text for kw in ["/feedback", "แบบประเมินความพึงพอใจ"]):
                nickname = state.get("full_name", "ผู้ใช้งาน")
                feedback_url = get_feedback_url(user_id, nickname)
                flex_msg = get_feedback_form_flex_message(feedback_url)
                # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                line_bot_api.reply_message(ReplyMessageRequest(
                    # pyrefly: ignore [unexpected-keyword]
                    reply_token=reply_token,
                    messages=[
                        # pyrefly: ignore [missing-argument]
                        TextMessage(text="ขอบคุณมากๆ เลยนะคะที่อยากร่วมให้ข้อเสนอแนะกับปุยใจ 🌿💛 สามารถกดทำแบบประเมินความพึงพอใจได้จากปุ่มด้านล่างนี้ได้เลยค่ะ ✨"),
                        # pyrefly: ignore [missing-argument, unexpected-keyword]
                        FlexMessage(alt_text="แบบประเมินความพึงพอใจ PUIJAI", contents=FlexContainer.from_dict(flex_msg))
                    ]
                ))
                return

            # Feedback confirmation button handler
            if button_id == "confirm_feedback" or any(kw in user_text for kw in ["ยืนยันทำแบบประเมินความพึงพอใจ", "ทำแบบประเมินเสร็จแล้ว"]):
                state["feedback_submitted"] = True
                save_db(user_id, state)
                # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                line_bot_api.reply_message(ReplyMessageRequest(
                    # pyrefly: ignore [unexpected-keyword]
                    reply_token=reply_token,
                    messages=[
                        # pyrefly: ignore [missing-argument]
                        TextMessage(text="ขอบคุณจากใจเลยนะคะที่ทำแบบประเมินความพึงพอใจให้ปุยใจ 🌿💛 ทุกข้อเสนอแนะมีค่ามากๆ ในการพัฒนาน้องปุยใจให้ดูแลทุกคนได้ดียิ่งขึ้นค่ะ ✨\n\n'การใจดีกับตัวเอง คือพลังใจที่ดีที่สุด 💖' อ่อนโยนกับตัวเองเยอะๆ น้า ✨")
                    ]
                ))
                return


            # Score rating prompt handler (from 📊 ประเมิน 0-10 button or /score command)
            if button_id == "rate_score_prompt" or user_text.lower().strip() in ["/score", "/ประเมิน", "ประเมิน 0-10", "ประเมินตนเอง", "ประเมินความหนักเบา"]:
                # pyrefly: ignore [unknown-name]
                flex_score_card = get_score_rating_flex_message()
                # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                line_bot_api.reply_message(ReplyMessageRequest(
                    # pyrefly: ignore [unexpected-keyword]
                    reply_token=reply_token,
                    messages=[
                        # pyrefly: ignore [bad-argument-type, missing-argument, unexpected-keyword]
                        FlexMessage(alt_text="📊 ประเมินความหนัก-เบา (0-10 คะแนน)", contents=FlexContainer.from_dict(flex_score_card))
                    ]
                ))
                return



            if button_id == "confirm_breathing" or (button_id and button_id.startswith("breathe_done")) or user_text in ["ทำเสร็จแล้ว 🌿", "ทำเสร็จแล้วครับ 🌿", "ทำเสร็จแล้วค่ะ 🌿"]:
                state["tr01_completed"] = True
                save_db(user_id, state)
                # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                line_bot_api.reply_message(ReplyMessageRequest(
                    # pyrefly: ignore [unexpected-keyword]
                    reply_token=reply_token,
                    messages=[
                        # pyrefly: ignore [missing-argument]
                        TextMessage(text="เก่งมากๆ เลยนะคะที่สละเวลามาทำฝึกสติผ่อนคลายกายใจ 🌿✨ ปุยใจบันทึกการทำกิจกรรมให้เรียบร้อยแล้วน้า อ่อนโยนกับตัวเองเยอะๆ นะคะ 💖")
                    ]
                ))
                return

            # Explicit Breathing Exercise Shortcut Command Handler (when user types '/breathing', '/relax', '/พักใจ', '/พักประโยค', '/หายใจ', 'พักจากประโยคในหัว', etc.)
            breathing_cmds = ["/breathing", "/relax", "/พักใจ", "/พักประโยค", "/หายใจ", "พักจากประโยคในหัว", "ขอฝึกหายใจ", "ขอฝึกสติ", "ฝึกหายใจ", "ขอพักใจ"]
            if button_id == "request_breathing" or user_text.lower().strip() in breathing_cmds or any(kw in user_text.lower().strip() for kw in ["/breathing", "/relax", "/พักประโยค", "พักจากประโยคในหัว"]):
                state["tr01_shown"] = True
                save_db(user_id, state)
                flex_msg = get_breathing_flex_message(score=state.get("last_score"))
                # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                line_bot_api.reply_message(ReplyMessageRequest(
                    # pyrefly: ignore [unexpected-keyword]
                    reply_token=reply_token,
                    messages=[
                        # pyrefly: ignore [missing-argument]
                        TextMessage(text="ปุยใจจัดส่งกิจกรรมผ่อนคลาย 'พักจากประโยคในหัว' ให้แล้วนะคะ 🌿💛 ลองทำตามขั้นตอนด้านล่างนี้ได้เลยค่ะ ✨"),
                        # pyrefly: ignore [missing-argument, unexpected-keyword]
                        FlexMessage(alt_text="🍃 พักจากประโยคในหัว", contents=FlexContainer.from_dict(flex_msg))
                    ]
                ))
                return

            # Explicit D1 Assessment Request Handler (when user types '/d1', '/D1', 'd1', etc.)
            d1_cmds = ["/d1", "d1", "d1_pre", "d1_post", "แบบประเมิน d1", "ขอลิงก์ d1", "[ระบบ: d1]", "[ระบบ: ข้าม d1]"]
            if user_text.lower().strip() in d1_cmds or user_text.lower().strip() in ["/d1", "d1"]:
                nickname = state.get("full_name", "ผู้ใช้งาน")
                d1_url = get_d1_url(user_id, nickname)
                flex_msg = get_d1_flex_message('pre', d1_url)
                # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                line_bot_api.reply_message(ReplyMessageRequest(
                    # pyrefly: ignore [unexpected-keyword]
                    reply_token=reply_token,
                    messages=[
                        # pyrefly: ignore [missing-argument]
                        TextMessage(text="ปุยใจจัดส่งแบบสอบถาม D1 ให้เรียบร้อยแล้วนะคะ 🌿💛 สามารถกดทำผ่านปุ่มด้านล่างได้เลยค่ะ ✨"),
                        # pyrefly: ignore [missing-argument, unexpected-keyword]
                        FlexMessage(alt_text="แบบสอบถาม D1 (ก่อนการทดสอบ)", contents=FlexContainer.from_dict(flex_msg))
                    ]
                ))
                return

            # Explicit D7 Assessment Request Handler (when user types '/d7', '/D7', 'd7', etc.)
            d7_cmds = ["/d7", "d7", "แบบประเมิน d7", "ขอลิงก์ d7", "[ระบบ: d7]"]
            if user_text.lower().strip() in d7_cmds or user_text.lower().strip() in ["/d7", "d7"]:
                nickname = state.get("full_name", "ผู้ใช้งาน")
                d7_url = get_d7_url(user_id, nickname)
                flex_msg = get_d7_flex_message(d7_url)
                # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                line_bot_api.reply_message(ReplyMessageRequest(
                    # pyrefly: ignore [unexpected-keyword]
                    reply_token=reply_token,
                    messages=[
                        # pyrefly: ignore [missing-argument]
                        TextMessage(text="ปุยใจจัดส่งแบบสอบถาม D7 ให้เรียบร้อยแล้วนะคะ 🌿💛 สามารถกดทำผ่านปุ่มด้านล่างได้เลยค่ะ ✨"),
                        # pyrefly: ignore [missing-argument, unexpected-keyword]
                        FlexMessage(alt_text="แบบสอบถาม D7 (หลังการทดสอบ)", contents=FlexContainer.from_dict(flex_msg))
                    ]
                ))
                return

            # Explicit Registration Request Handler (when user types 'ลงทะเบียน', '/register', 'ยังไม่ลงทะเบียน', etc.)
            reg_request_kws = ["ลงทะเบียน", "ขอลงทะเบียน", "ขอลิงก์ลงทะเบียน", "สมัครสมาชิก", "ลงทะเบียนใหม่", "ยังไม่ได้ลงทะเบียน", "ยังไม่ลงทะเบียน", "ไม่ได้ลงทะเบียน", "/register", "register", "ขอลงทะเบียนอีกครั้ง", "[ระบบ: ลงทะเบียน]"]
            is_explicit_reg_request = (
                button_id == "request_registration"
                or user_text.lower().strip() in reg_request_kws
                or any(kw in user_text for kw in ["ขอลงทะเบียน", "ขอลิงก์ลงทะเบียน", "ยังไม่ได้ลงทะเบียน", "ยังไม่ลงทะเบียน", "ไม่ได้ลงทะเบียน", "ลงทะเบียนใหม่", "/register", "/reset_reg"])
                or user_text.strip() == "ลงทะเบียน"
            )

            # Registration Check & Manual Confirmation Button Handler (Strict Google Form Verification)
            if button_id == "confirm_registration" or any(kw in user_text for kw in ["ลงทะเบียนเสร็จแล้ว", "ยืนยันการลงทะเบียน", "ลงทะเบียนเรียบร้อยแล้ว", "ยืนยันลงทะเบียน", "ลงทะเบียนแล้ว"]):
                # Always check session_store directly to see if Google Form webhook callback set is_registered = True
                try:
                    fresh_db_state = session_store.get(user_id)
                    if fresh_db_state and fresh_db_state.get("is_registered", False):
                        state.update(fresh_db_state)
                        user_states[user_id] = state
                except Exception as e:
                    print(f"⚠️ Error checking registration state from DB: {e}")

                if state.get("is_registered", False):
                    state["intro_consent"] = True
                    state["registration_step"] = "completed"
                    state.pop("pending_registration", None)
                    save_db(user_id, state)
                    # pyrefly: ignore [missing-argument, missing-attribute]
                    line_bot_api.reply_message(ReplyMessageRequest(
                        # pyrefly: ignore [unexpected-keyword]
                        reply_token=reply_token,
                        messages=[
                            # pyrefly: ignore [missing-argument]
                            TextMessage(text="✅ ปุยใจพบข้อมูลการลงทะเบียนของคุณในระบบเรียบร้อยแล้วค่ะ! ยินดีต้อนรับสู่ปุยใจนะคะ 🌿\n\nพิมพ์ทักทายหรือพิมพ์ 'พร้อมเริ่ม' เพื่อเริ่มพูดคุยกับปุยใจได้เลยค่ะ ☁️")
                        ]
                    ))
                    return
                else:
                    # Strict Verification: User has not completed Google Form yet!
                    from config import get_registration_url
                    profile_name = state.get("display_name") or ""
                    try:
                        if line_bot_api and not profile_name:
                            profile = line_bot_api.get_profile(user_id)
                            profile_name = profile.display_name
                            state["display_name"] = profile_name
                    except Exception:
                        pass
                    reg_url = get_registration_url(user_id, profile_name)
                    reg_flex = get_registration_flex_message(reg_url)
                    
                    reg_quick_reply = QuickReply(
                        items=[
                            # pyrefly: ignore [missing-argument]
                            QuickReplyItem(
                                # pyrefly: ignore [missing-argument]
                                action=PostbackAction(
                                    label="ตรวจสอบการลงทะเบียนอีกครั้ง ✨",
                                    data=json.dumps({"button_id": "confirm_registration", "text": "ตรวจสอบการลงทะเบียนอีกครั้ง ✨"}),
                                    # pyrefly: ignore [unexpected-keyword]
                                    display_text="ตรวจสอบการลงทะเบียนอีกครั้ง ✨"
                                )
                            )
                        ]
                    )
                    
                    # pyrefly: ignore [missing-argument, missing-attribute]
                    line_bot_api.reply_message(ReplyMessageRequest(
                        # pyrefly: ignore [unexpected-keyword]
                        reply_token=reply_token,
                        messages=[
                            # pyrefly: ignore [missing-argument]
                            TextMessage(text="ปุยใจยังไม่พบข้อมูลการลงทะเบียนของคุณในระบบ Google Form เลยค่ะ 🌿\n\nรบกวนคลิกกรอก Google Form ตามลิงก์ในแบบฟอร์มด้านล่างนี้ให้เสร็จเรียบร้อยก่อน แล้วค่อยกดยืนยันอีกครั้งนะคะ ✨"),
                            # pyrefly: ignore [missing-argument, unexpected-keyword]
                            FlexMessage(alt_text="ลงทะเบียนใช้งาน ปุยใจ", contents=FlexContainer.from_dict(reg_flex), quick_reply=reg_quick_reply)
                        ]
                    ))
                    return

            if not state.get("is_registered", False):
                # Always check session_store directly in case user registered previously or via callback
                try:
                    fresh_db_state = session_store.get(user_id)
                    if fresh_db_state and fresh_db_state.get("is_registered", False):
                        state.update(fresh_db_state)
                        user_states[user_id] = state
                except Exception as e:
                    print(f"⚠️ Error checking registration state from DB: {e}")

            # Re-check if registered now OR if explicit registration requested
            if is_explicit_reg_request or not state.get("is_registered", False):
                from config import get_registration_url
                profile_name = state.get("display_name") or ""
                try:
                    if line_bot_api and not profile_name:
                        profile = line_bot_api.get_profile(user_id)
                        profile_name = profile.display_name
                        state["display_name"] = profile_name
                except Exception:
                    pass
                reg_url = get_registration_url(user_id, profile_name)
                
                # Store pending registration marker for callback matching
                state["pending_registration"] = {
                    "user_id": user_id,
                    "display_name": profile_name,
                    "requested_at": time.time()
                }
                save_db(user_id, state)
                
                welcome_msg1, welcome_msg2 = registration_request_text()
                reg_flex = get_registration_flex_message(reg_url)
                
                reg_quick_reply = QuickReply(
                    items=[
                        # pyrefly: ignore [missing-argument]
                        QuickReplyItem(
                            # pyrefly: ignore [missing-argument]
                            action=PostbackAction(
                                label="ยืนยันลงทะเบียน ✨",
                                data=json.dumps({"button_id": "confirm_registration", "text": "ยืนยันลงทะเบียน ✨"}),
                                # pyrefly: ignore [unexpected-keyword]
                                display_text="ยืนยันลงทะเบียน ✨"
                            )
                        )
                    ]
                )
                
                # pyrefly: ignore [missing-argument, missing-attribute]
                line_bot_api.reply_message(ReplyMessageRequest(
                    # pyrefly: ignore [unexpected-keyword]
                    reply_token=reply_token,
                    messages=[
                        # pyrefly: ignore [missing-argument]
                        TextMessage(text=welcome_msg1),
                        # pyrefly: ignore [missing-argument]
                        TextMessage(text=welcome_msg2),
                        # pyrefly: ignore [missing-argument, unexpected-keyword]
                        FlexMessage(alt_text="ลงทะเบียนใช้งาน ปุยใจ", contents=FlexContainer.from_dict(reg_flex), quick_reply=reg_quick_reply)
                    ]
                ))
                return



            # Double Click Prevention
            button_id = None
            id_match = re.search(r'\[ID:\s*([^\]]+)\]', user_text)
            if id_match:
                button_id = id_match.group(1).strip()
                user_text = re.sub(r'\s*\[ID:\s*[^\]]+\]', '', user_text).strip()
                if "processed_buttons" not in state or not isinstance(state["processed_buttons"], list):
                    state["processed_buttons"] = []
                if button_id in state["processed_buttons"]:
                    # pyrefly: ignore [missing-argument, missing-attribute]
                    line_bot_api.reply_message(ReplyMessageRequest(
                        # pyrefly: ignore [unexpected-keyword]
                        reply_token=reply_token,
                        # pyrefly: ignore [missing-argument]
                        messages=[TextMessage(text="ปุ่มนี้กดไปแล้วนะคะ ✨")]
                    ))
                    return
                else:
                    state["processed_buttons"].append(button_id)
                    save_db(user_id, state)

            if "คุยกับปุยใจต่อ" in user_text or "บันทึกผลการประเมินและคุยต่อ" in user_text or (button_id and (button_id.startswith("done_d1") or button_id.startswith("done_d1"))):
                nickname = state.get("full_name", "")
                name_part = f"คุณ{nickname}" if nickname else "คุณ"
                reply_text = f"ปุยใจพร้อมพูดคุยและอยู่ข้างๆ {name_part}เสมอเลยนะคะ 💛 มีเรื่องอะไรอยากเล่าหรือระบายให้ปุยใจฟังในตอนนี้ไหมเอ่ย ✨"
                # pyrefly: ignore [missing-argument, missing-attribute]
                line_bot_api.reply_message(ReplyMessageRequest(
                    # pyrefly: ignore [unexpected-keyword]
                    reply_token=reply_token,
                    # pyrefly: ignore [missing-argument]
                    messages=[TextMessage(text=reply_text)]
                ))
                return

            # Capture Feedback
            if user_text.startswith("[ระบบ: Feedback"):
                if "daily_progress" not in state or not isinstance(state["daily_progress"], dict):
                    state["daily_progress"] = {"completed_activities": [], "feedback": []}
                if "feedback" not in state["daily_progress"]:
                    state["daily_progress"]["feedback"] = []
                state["daily_progress"]["feedback"].append({
                    "day": state["day"],
                    "turn": state["conversation_turns"],
                    "timestamp": time.time()
                })
                save_db(user_id, state)
                # pyrefly: ignore [missing-argument, missing-attribute]
                line_bot_api.reply_message(ReplyMessageRequest(
                    # pyrefly: ignore [unexpected-keyword]
                    reply_token=reply_token,
                    # pyrefly: ignore [missing-argument]
                    messages=[TextMessage(text="ขอบคุณที่แบ่งปันสิ่งนี้ให้ปุยใจรู้นะคะ เพราะมันช่วยให้ปุยใจเข้าใจคุณมากขึ้นและตอบสนองคุณได้ดีขึ้น ✨")]
                ))
                return

            # D1 / ST-5 Assessment State Machine (Google Form Redirect)
            if user_text in ["[ระบบ: เริ่มทำแบบประเมิน ST-5 (pre)]", "[ระบบ: เริ่มทำแบบประเมิน D1 (pre)]", "เริ่มทำแบบประเมินความเครียด (เริ่มต้น) 🟢", "เริ่มทำแบบสอบถาม D1 (เริ่มต้น) 🟢"]:
                profile_name = ""
                try:
                    if line_bot_api:
                        profile = line_bot_api.get_profile(user_id)
                        profile_name = profile.display_name
                except Exception:
                    pass
                d1_url = get_d1_url(user_id, profile_name)
                flex_msg = get_d1_flex_message('pre', d1_url)
                # pyrefly: ignore [missing-argument, missing-attribute]
                line_bot_api.reply_message(ReplyMessageRequest(
                    # pyrefly: ignore [unexpected-keyword]
                    reply_token=reply_token,
                    # pyrefly: ignore [missing-argument, unexpected-keyword]
                    messages=[FlexMessage(alt_text="แบบสอบถาม D1 (ก่อนการทดสอบ)", contents=FlexContainer.from_dict(flex_msg))]
                ))
                return
            
            if user_text in ["[ระบบ: เริ่มทำแบบประเมิน ST-5 (post)]", "[ระบบ: เริ่มทำแบบประเมิน D1 (post)]", "เริ่มทำแบบประเมินความเครียด (หลังกิจกรรม) 🟢", "เริ่มทำแบบสอบถาม D1 (หลังกิจกรรม) 🟢"]:
                profile_name = ""
                try:
                    if line_bot_api:
                        profile = line_bot_api.get_profile(user_id)
                        profile_name = profile.display_name
                except Exception:
                    pass
                d1_url = get_d1_url(user_id, profile_name)
                flex_msg = get_d1_flex_message('post', d1_url)
                # pyrefly: ignore [missing-argument, missing-attribute]
                line_bot_api.reply_message(ReplyMessageRequest(
                    # pyrefly: ignore [unexpected-keyword]
                    reply_token=reply_token,
                    # pyrefly: ignore [missing-argument, unexpected-keyword]
                    messages=[FlexMessage(alt_text="แบบสอบถาม D1 (หลังกิจกรรม)", contents=FlexContainer.from_dict(flex_msg))]
                ))
                return

            # Confirmations when user clicks "ยืนยันทำ D1 เริ่มต้น", "ยืนยันทำ D1 ก่อนเริ่ม", etc.
            if any(kw in user_text for kw in ["ยืนยันทำ D1 เริ่มต้น", "ยืนยันทำ D1 ก่อนเริ่ม"]):
                if state.get("d1_pre") is not None:
                    results_flex = get_d1_results_flex_message('pre', state["d1_pre"], "เครียดน้อย" if state["d1_pre"] <= 4 else "เครียดปานกลาง" if state["d1_pre"] <= 7 else "เครียดมาก")
                    # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                    line_bot_api.reply_message(ReplyMessageRequest(
                        # pyrefly: ignore [unexpected-keyword]
                        reply_token=reply_token,
                        messages=[
                            # pyrefly: ignore [missing-argument]
                            TextMessage(text="คุณได้ทำแบบสอบถามชุดนี้เรียบร้อยแล้วนะคะ ✨ ขอบคุณมากเลยน้า 💛 ปุยใจบันทึกข้อมูลเรียบร้อยแล้วค่ะ"),
                            # pyrefly: ignore [missing-argument, unexpected-keyword]
                            FlexMessage(alt_text="ผลการประเมิน D1", contents=FlexContainer.from_dict(results_flex))
                        ]
                    ))
                    return
                else:
                    profile_name = ""
                    try:
                        if line_bot_api:
                            profile = line_bot_api.get_profile(user_id)
                            profile_name = profile.display_name
                    except Exception:
                        pass
                    d1_url = get_d1_url(user_id, profile_name)
                    d1_flex = get_d1_flex_message('pre', d1_url)
                    
                    # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                    line_bot_api.reply_message(ReplyMessageRequest(
                        # pyrefly: ignore [unexpected-keyword]
                        reply_token=reply_token,
                        messages=[
                            # pyrefly: ignore [missing-argument]
                            TextMessage(text="ปุยใจยังไม่พบข้อมูลแบบสอบถาม D1 (ก่อนการทดสอบ) ของคุณในระบบเลยค่ะ 🌿\n\nรบกวนคลิกปุ่ม 'เริ่มทำแบบสอบถาม D1 📝' เพื่อกรอก Google Form ให้เสร็จเรียบร้อยก่อน แล้วค่อยกดยืนยันอีกครั้งนะคะ ✨"),
                            # pyrefly: ignore [missing-argument, unexpected-keyword]
                            FlexMessage(alt_text="แบบสอบถาม D1 (ก่อนการทดสอบ)", contents=FlexContainer.from_dict(d1_flex))
                        ]
                    ))
                    return

            if "ยืนยันทำ ST-5 หลังกิจกรรม" in user_text or "ยืนยันทำ D1 หลังกิจกรรม" in user_text:
                if state.get("d1_post") is not None:
                    pre_score = state.get("d1_pre") or 0
                
                    # pyrefly: ignore [unsupported-operation]
                    avg_score = (pre_score + state.get("d1_")) / 2.0
                    summary_text = get_day_7_summary_text(state, avg_score)
                    results_flex = get_d1_results_flex_message('', state.get("d1"), "เครียดน้อย" if state.get("d1_post") <= 4 else "เครียดปานกลาง" if state.get("d1_post") <= 7 else "เครียดมาก")
                    
                    nickname = state.get("full_name", "ผู้ใช้งาน")
                    d7_url = get_d7_url(user_id, nickname)
                    d7_flex = get_d7_flex_message(d7_url)
                    state["d7_shown"] = True
                    save_db(user_id, state)

                    # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                    line_bot_api.reply_message(ReplyMessageRequest(
                        # pyrefly: ignore [unexpected-keyword]
                        reply_token=reply_token,
                        messages=[
                            # pyrefly: ignore [missing-argument]
                            TextMessage(text="ปุยใจพบบันทึกแบบสอบถาม D1 (หลังกิจกรรม) ของคุณเรียบร้อยแล้วนะคะ ✨ ขอบคุณมากเลยน้า 💛"),
                            # pyrefly: ignore [missing-argument, unexpected-keyword]
                            FlexMessage(alt_text="ผลการประเมิน D1", contents=FlexContainer.from_dict(results_flex)),
                            # pyrefly: ignore [missing-argument]
                            TextMessage(text=f"✨ สรุปพัฒนาการสัปดาห์ที่ 1 จากปุยใจ:\n\n{summary_text}"),
                            # pyrefly: ignore [missing-argument, unexpected-keyword]
                            FlexMessage(alt_text="แบบสอบถาม D7 (หลังการทดสอบ)", contents=FlexContainer.from_dict(d7_flex))
                        ]
                    ))
                    return
                else:
                    profile_name = ""
                    try:
                        if line_bot_api:
                            profile = line_bot_api.get_profile(user_id)
                            profile_name = profile.display_name
                    except Exception:
                        pass
                    d1_url = get_d1_url(user_id, profile_name)
                    d1_flex = get_d1_flex_message('post', d1_url)
                    
                    # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                    line_bot_api.reply_message(ReplyMessageRequest(
                        # pyrefly: ignore [unexpected-keyword]
                        reply_token=reply_token,
                        messages=[
                            # pyrefly: ignore [missing-argument]
                            TextMessage(text="ปุยใจยังไม่พบข้อมูลแบบสอบถาม D1 (หลังกิจกรรม) ของคุณในระบบเลยค่ะ 🌿\n\nรบกวนคลิกปุ่ม 'เริ่มทำแบบสอบถาม D1 📝' เพื่อกรอก Google Form ให้เสร็จเรียบร้อยก่อน แล้วค่อยกดยืนยันอีกครั้งนะคะ ✨"),
                            # pyrefly: ignore [missing-argument, unexpected-keyword]
                            FlexMessage(alt_text="แบบสอบถาม D1 (หลังกิจกรรม)", contents=FlexContainer.from_dict(d1_flex))
                        ]
                    ))
                    return
            
            if not state["intro_consent"] and any(w in user_text for w in ["พร้อม", "ยอมรับ", "ตกลง"]):
                state["intro_consent"] = True
                state["waiting_for_nickname"] = True
                save_db(user_id, state)
                
                welcome_nickname_prompt = (
                    "สวัสดีค่ะ ยินดีต้อนรับเข้าสู่ปุยใจนะคะ 🌿\n\n"
                    "น้องปุยใจเป็น AI เพื่อนคู่คิดที่จะคอยรับฟังและเป็นพื้นที่ปลอดภัยให้คุณได้ระบายใจเสมอเลยนะ 💛\n\n"
                    "ก่อนเริ่มคุยกัน อยากให้ปุยใจเรียกว่าอะไรดีคะ?\n"
                    "(พิมพ์ชื่อเล่นหรือชื่อที่ชอบส่งมาได้เลยน้า) ✨"
                )
                # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                line_bot_api.reply_message(ReplyMessageRequest(
                    # pyrefly: ignore [unexpected-keyword]
                    reply_token=reply_token,
                    # pyrefly: ignore [missing-argument]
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
                user_text = "เริ่มวันใหม่แล้ว ปุยใจอยู่ไหนนะ"
                if state["day"] == 7 and state.get("d1_post") is None and not state.get("d1_post_shown", False): show_d1_post = True
            elif not user_text.startswith("[ระบบ") and not user_text.startswith("ประมวลผลการประเมิน"):
                state["conversation_turns"] += 1
                if state.get("d1_pre") is None and not state.get("d1_pre_shown", False) and state["conversation_turns"] >= 2:
                    show_d1_pre = True

            if "ทำเสร็จแล้ว" in user_text:
                state["tr01_completed"] = True
            if "ตอนค่ำ" in user_text:
                state["homework_completed"] = True

            was_tr01_completed = state.get("tr01_completed", False)
            was_hw_completed = state.get("homework_completed", False)

            score_extracted = None
            is_score_response = False
            if state.get("waiting_for_score", False) and not state.get("tr01_shown", False):
                score_extracted, has_resistance = extract_score_via_gemini(client, user_text)
                if has_resistance:
                    state["waiting_for_score"] = False
                elif score_extracted is None:
                    guidance_reply = "ช่วยบอกตัวเลขความรู้สึกของคุณจาก 0-10 อีกทีได้ไหมคะ เพื่อให้ปุยใจช่วยคุณได้ตรงจุดมากขึ้น ✨"
                    # pyrefly: ignore [missing-argument, missing-attribute]
                    line_bot_api.reply_message(ReplyMessageRequest(
                        # pyrefly: ignore [unexpected-keyword]
                        reply_token=reply_token,
                        # pyrefly: ignore [missing-argument]
                        messages=[TextMessage(text=guidance_reply)]
                    ))
                    return
                else:
                    state["waiting_for_score"] = False
                    is_score_response = True
            else:
                score_extracted, _ = extract_score_via_gemini(client, user_text)

            state["history"].append({"role": "user", "text": user_text})
            state["history"] = trim_stored_history(state["history"])

            # Continuously update user story context memory so AI seamlessly remembers ongoing backstory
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

            bot_reply_response = None
            safety_result = "SAFE"
            bot_reply = ""

            # Parallel Safety & Reply Generation
            if is_score_response:
                if score_extracted >= 5:
                    # Classify user state to recommend a customized exercise
                    axis, base, reason = classify_practice_selection(client, state.get("history", []), user_text)
                    mapping = {
                        "aversion": {"body": "AV-B01", "thought": "AV-T01", "heart": "AV-H01"},
                        "craving_disappointment": {"body": "CR-B01", "thought": "CR-T01", "heart": "CR-H01"},
                        "confusion": {"body": "CF-B01", "thought": "CF-T01", "heart": "CF-H01"}
                    }
                    practice_code = mapping.get(axis, mapping["confusion"]).get(base, "CF-B01")
                    state["suggested_practice"] = practice_code
                    save_db(user_id, state)
                    
                    practice_details = PRACTICES.get(practice_code, PRACTICES["CF-B01"])
                    nickname_display = state.get("nickname") or state.get("full_name") or ""
                    m1, m2, m3 = get_random_practice_invite_messages(
                        score_extracted,
                        practice_details["title"],
                        practice_details["use_case"],
                        nickname_display
                    )
                    bot_reply = f"{m1}\n\n{m2}\n\n{m3}"
                else:
                    nickname_display = state.get("nickname") or state.get("full_name") or ""
                    name_part = f"คุณ{nickname_display}" if nickname_display else "คุณ"
                    bot_reply = (
                        f"ฟังความรู้สึกระดับ {score_extracted}/10 แล้ว ปุยใจรับรู้และสัมผัสได้ถึงความใจเย็นและอารมณ์ของ{name_part}ในตอนนี้เลยน้า 💛 ปุยใจคอยอยู่เคียงข้างเสมอนะคะ\n\n"
                        "เก่งมากๆ เลยนะที่เปิดโอกาสให้ตัวเองได้ระบายและดูแลใจในวันนี้ อย่าลืมอ่อนโยนกับตัวเองเยอะๆ น้า 🌿\n\n"
                        "อยากลองทำกิจกรรมสั้นๆ เพื่อผ่อนคลายความรู้สึกไปพร้อมกับปุยใจไหมเอ่ย ✨"
                    )
            elif not is_emergency:
                if should_skip_safety_screening(user_text, image_bytes, audio_bytes):
                    try:
                        bot_reply_response = generate_content_with_fallback(
                            client=client,
                            contents=formatted_contents,
                            instruction=instruction,
                            temperature=0.7
                        )
                    except Exception as e:
                        print(f"🚨 Error generating content: {e}")
                else:
                    print("⚡ [Parallel Exec] Running safety screening and content generation in parallel...")
                    with ThreadPoolExecutor(max_workers=2) as parallel_executor:
                        safety_future = parallel_executor.submit(
                            check_user_safety,
                            client,
                            user_text,
                            image_bytes,
                            image_mime,
                            audio_bytes,
                            "audio/x-m4a" if audio_bytes else None
                        )
                        reply_future = parallel_executor.submit(
                            generate_content_with_fallback,
                            client,
                            formatted_contents,
                            instruction,
                            temperature=0.7
                        )
                        
                        try:
                            safety_result = safety_future.result(timeout=25)
                            if safety_result == "RISK":
                                is_emergency = True
                                print("🚨 [Safety Match] AI safety screening classified text/media as RISK")
                        except Exception as se:
                            print(f"🚨 Safety screening future error: {se}")
                            
                        try:
                            bot_reply_response = reply_future.result(timeout=25)
                        except Exception as r_err:
                            print(f"🚨 Reply generation future error: {r_err}")

            # Crisis Escalation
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
                    # pyrefly: ignore [missing-argument]
                    TextMessage(text=m1),
                    # pyrefly: ignore [missing-argument]
                    TextMessage(text=m2),
                    # pyrefly: ignore [missing-argument]
                    TextMessage(text=m3),
                    # pyrefly: ignore [missing-argument, unexpected-keyword]
                    FlexMessage(alt_text="🚨 วิกฤตช่วยเหลือด่วน", contents=FlexContainer.from_dict(crisis_flex))
                ]
                
                # pyrefly: ignore [missing-argument, missing-attribute]
                line_bot_api.reply_message(ReplyMessageRequest(
                    # pyrefly: ignore [unexpected-keyword]
                    reply_token=reply_token,
                    messages=reply_messages
                ))
                return

            # Intercept Suggested Practice Invitation Responses (Text or Button Postback)
            is_start_button = button_id and button_id.startswith("start_practice_")
            is_skip_button = button_id and button_id.startswith("skip_practice_")
            # pyrefly: ignore [unknown-name]
            target_practice = suggested_practice or (button_id.replace("start_practice_", "") if is_start_button else None)

            if (target_practice or is_skip_button) and not is_emergency:
                if is_start_button or "พร้อมทำแบบฝึกหัด" in user_text or "พร้อม" in user_text or "ตกลง" in user_text or "ทำเลย" in user_text:
                    # pyrefly: ignore [unknown-name]
                    practice_code_to_start = target_practice or suggested_practice or "CF-B01"
                    # Start the practice!
                    state["active_practice"] = practice_code_to_start
                    state["practice_step"] = 1
                    state["suggested_practice"] = None
                    state["waiting_for_score"] = False
                    state["tr01_shown"] = True
                    save_db(user_id, state)
                    
                    practice_details = PRACTICES.get(practice_code_to_start, PRACTICES.get("CF-B01"))
                    flex_msg = get_practice_step_flex(practice_code_to_start, 1)
                    
                    # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                    line_bot_api.reply_message(ReplyMessageRequest(
                        # pyrefly: ignore [unexpected-keyword]
                        reply_token=reply_token,
                        # pyrefly: ignore [bad-argument-type, missing-argument, unexpected-keyword, unsupported-operation]
                        messages=[FlexMessage(alt_text=f"ขั้นตอนที่ 1/{len(practice_details['steps'])}", contents=FlexContainer.from_dict(flex_msg))]
                    ))
                    return
                elif is_skip_button or "ยังไม่อยากทำ" in user_text or "ไว้ก่อน" in user_text or "ไม่ทำ" in user_text:
                    # User declined the practice invitation
                    state["suggested_practice"] = None
                    state["waiting_for_score"] = False
                    state["tr01_shown"] = True
                    save_db(user_id, state)
                    
                    decline_text = "ไม่เป็นไรเลยนะคะ ปุยใจเข้าใจและเคารพความสะดวกของคุณจริง ๆ 💛\n---\nถ้าคุณพร้อมกลับมาเมื่อไหร่ ปุยใจจะยังอยู่ตรงนี้รับฟังคุณเสมอเลยค่ะ ✨"
                    # pyrefly: ignore [missing-argument]
                    reply_messages = [TextMessage(text=decline_text)]
                    
                    # Proactively show nightly homework if turns >= 5
                    current_task = DAILY_TASKS.get(state["day"])
                    if current_task and not state.get("homework_shown", False):
                        flex_hw = get_homework_flex_message(state["day"] if state["day"] <= 7 else 7, current_task)
                        if flex_hw:
                            # pyrefly: ignore [bad-argument-type, missing-argument, unexpected-keyword]
                            reply_messages.append(FlexMessage(alt_text="กิจกรรมท้ายวัน", contents=FlexContainer.from_dict(flex_hw)))
                            state["homework_shown"] = True
                            save_db(user_id, state)
                            
                    # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                    line_bot_api.reply_message(ReplyMessageRequest(
                        # pyrefly: ignore [unexpected-keyword]
                        reply_token=reply_token,
                        messages=reply_messages
                    ))
                    return

            # Intercept Active Guided Practice Flows
            active_practice = state.get("active_practice")
            if active_practice and not is_emergency:
                # Severe physical symptoms or human handoff request check
                severe_symptoms = ["แน่นหน้าอก", "หายใจลำบาก", "หมดสติคล้ายจะเป็นลม", "หายใจไม่ออก", "แน่นหน้าอกมาก", "เจ็บหน้าอกมาก"]
                human_handoff_requests = ["คุยกับคน", "คุยกับเจ้าหน้าที่", "สายด่วน", "ต้องการคนคุย", "ขอสาย", "หมอ"]
                
                if any(kw in user_text for kw in severe_symptoms) or any(kw in user_text for kw in human_handoff_requests):
                    state["active_practice"] = None
                    state["practice_step"] = 0
                    state["risk_level"] = "red"
                    save_db(user_id, state)
                    pass_control_to_human(user_id)
                    notify_admin_of_crisis(user_id, f"[หยุดการฝึกเนื่องจากมีอาการกายรุนแรงหรือต้องการคุยกับคน] ข้อความผู้ใช้: {user_text}")
                    
                    reply_text = (
                        "ปุยใจเป็นห่วงคุณมากเลยน้า ขออนุญาตหยุดการฝึกชั่วคราวเพื่อความปลอดภัยของคุณก่อนนะคะ 💛\n---\n"
                        "หากมีอาการทางกายรุนแรง โปรดติดต่อคนใกล้ชิดหรือหน่วยบริการฉุกเฉินน้า\n---\n"
                        "ปุยใจแจ้งผู้ดูแลและพี่ๆ นักจิตวิทยาให้เข้ามาร่วมดูแลคุณเรียบร้อยแล้วค่ะ ✨"
                    )
                    # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                    line_bot_api.reply_message(ReplyMessageRequest(
                        # pyrefly: ignore [unexpected-keyword]
                        reply_token=reply_token,
                        # pyrefly: ignore [missing-argument]
                        messages=[TextMessage(text=reply_text)]
                    ))
                    return

                # 1. Check if user wants to stop
                stop_keywords = ["หยุด", "พอแล้ว", "ไม่อยากทำ", "ไม่ทำ", "ยกเลิก", "stop", "หยุดทำกิจกรรม"]
                if any(kw in user_text for kw in stop_keywords):
                    state["active_practice"] = None
                    state["practice_step"] = 0
                    save_db(user_id, state)
                    
                    reply_text = "ไม่เป็นไรเลยนะคะ ปุยใจเข้าใจว่าตอนนี้คุณอาจยังไม่พร้อมทำอะไรเลย 💛\n---\nแค่คุณอยากพักไว้ก่อนก็ได้ ปุยใจยังอยู่ตรงนี้เสมอเมื่อคุณพร้อมคุยอีกครั้งนะคะ ✨"
                    # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                    line_bot_api.reply_message(ReplyMessageRequest(
                        # pyrefly: ignore [unexpected-keyword]
                        reply_token=reply_token,
                        # pyrefly: ignore [missing-argument]
                        messages=[TextMessage(text=reply_text)]
                    ))
                    return
                
                # 2. Check if user selected a Difference Check rating
                ratings_map = {
                    "เหมือนเดิม": "same",
                    "ผ่อนคลายขึ้น": "better",
                    "โล่งขึ้น": "clearer",
                    "ไม่แน่ใจ": "notsure",
                    "หนักขึ้น": "worse"
                }
                rating_match = None
                for label in ratings_map:
                    if label in user_text:
                        rating_match = label
                        break
                        
                if rating_match:
                    # Handle Difference Check rating
                    if rating_match == "หนักขึ้น":
                        # Stop exercise immediately, praise effort & courage, end today's learning
                        state["active_practice"] = None
                        state["practice_step"] = 0
                        state["tr01_completed"] = False
                        state["homework_completed"] = True # Locks homework/ends session
                        
                        if "daily_progress" not in state or not isinstance(state["daily_progress"], dict):
                            state["daily_progress"] = {"completed_activities": [], "feedback": []}
                        state["daily_progress"]["feedback"].append({
                            "day": state["day"],
                            "turn": state["conversation_turns"],
                            "type": "practice_diff_check",
                            "rating": "worse",
                            "timestamp": time.time()
                        })
                        save_db(user_id, state)
                        
                        reply_text = "ขอบคุณมากเลยน้าที่ลองทำกิจกรรมนี้กับปุยใจ ปุยใจรับรู้ถึงความพยายามของคุณมากๆ เลย 💛\n---\nวันนี้เราพักผ่อนกันก่อนดีกว่านะคะ ไม่ต้องเกรงใจเลยน้า ✨"
                        # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                        line_bot_api.reply_message(ReplyMessageRequest(
                            # pyrefly: ignore [unexpected-keyword]
                            reply_token=reply_token,
                            # pyrefly: ignore [missing-argument]
                            messages=[TextMessage(text=reply_text)]
                        ))
                        return
                    else:
                        # User feels better, same, clearer, or not sure
                        state["active_practice"] = None
                        state["practice_step"] = 0
                        state["tr01_completed"] = True
                        
                        if "daily_progress" not in state or not isinstance(state["daily_progress"], dict):
                            state["daily_progress"] = {"completed_activities": [], "feedback": []}
                        state["daily_progress"]["feedback"].append({
                            "day": state["day"],
                            "turn": state["conversation_turns"],
                            "type": "practice_diff_check",
                            "rating": ratings_map[rating_match],
                            "timestamp": time.time()
                        })
                        save_db(user_id, state)
                        
                        if rating_match == "ผ่อนคลายขึ้น" or rating_match == "โล่งขึ้น":
                            comfort_text = "ดีใจมากเลยน้า ✨ เห็นว่าคุณรู้สึกดีขึ้นปุยใจก็ปลื้มใจเลยค่ะ เก่งมากๆ เลยนะที่ลองทำกิจกรรมนี้ 💛"
                        elif rating_match == "ไม่แน่ใจ":
                            comfort_text = "ไม่เป็นไรเลยนะคะ คุณไม่ต้องเร่งตัวเองให้เปลี่ยนทันที แค่ลองทำก็เพียงพอแล้ว 🌿 ปุยใจจะค่อย ๆ ดูแลใจไปกับคุณนะ ✨"
                        else:
                            comfort_text = "ขอบคุณที่เล่าให้ปุยใจฟังนะคะ 🌿 เป็นกำลังใจให้เสมอเลยนะ ปุยใจคอยอยู่ข้างๆ นะคะ ✨"
                        # pyrefly: ignore [missing-argument]
                        reply_messages = [TextMessage(text=comfort_text)]
                        
                        # Show progress banner
                        total_tasks = 3 if state["day"] in [1, 7] else 2
                        completed_tasks = 0
                        if state["day"] in [1, 7]:
                            if (state["day"] == 1 and state.get("d1_pre") is not None) or (state["day"] == 7 and state.get("d1_pre") is not None):
                                completed_tasks += 1
                        if state.get("tr01_completed", False):
                            completed_tasks += 1
                        if state.get("homework_completed", False):
                            completed_tasks += 1
                            
                        progress_text = f"เก่งมากเลยนะคะ วันนี้คุณทำกิจกรรมสำเร็จไป {completed_tasks} จาก {total_tasks} อย่างแล้วน้า ปุยใจภูมิใจในตัวคุณมากเลยค่ะ 🐱"
                        # pyrefly: ignore [bad-argument-type, missing-argument]
                        reply_messages.append(TextMessage(text=progress_text))
                        
                        # Trigger nightly homework
                        current_task = DAILY_TASKS.get(state["day"])
                        if current_task and not state.get("homework_shown", False):
                            flex_hw = get_homework_flex_message(state["day"] if state["day"] <= 7 else 7, current_task)
                            if flex_hw:
                                # pyrefly: ignore [bad-argument-type, missing-argument, unexpected-keyword]
                                reply_messages.append(FlexMessage(alt_text="กิจกรรมท้ายวัน", contents=FlexContainer.from_dict(flex_hw)))
                                state["homework_shown"] = True
                                save_db(user_id, state)
                                
                        # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                        line_bot_api.reply_message(ReplyMessageRequest(
                            # pyrefly: ignore [unexpected-keyword]
                            reply_token=reply_token,
                            messages=reply_messages
                        ))
                        return
            
            # 3. Check for next step progress
            if "ถัดไป" in user_text:
                # pyrefly: ignore [bad-argument-type]
                practice_details = PRACTICES.get(active_practice)
                if practice_details:
                    total_steps = len(practice_details["steps"])
                    curr_step = state.get("practice_step", 1)
                    next_step = curr_step + 1
                    
                    if next_step <= total_steps:
                        state["practice_step"] = next_step
                        # Record practice step progress
                        if "daily_progress" not in state or not isinstance(state["daily_progress"], dict):
                            state["daily_progress"] = {"completed_activities": [], "feedback": []}
                        state["daily_progress"]["feedback"].append({
                            "day": state["day"],
                            "turn": state["conversation_turns"],
                            "type": "practice_step_progress",
                            "practice": active_practice,
                            "step": next_step,
                            "timestamp": time.time()
                        })
                        save_db(user_id, state)
                        
                        # Micro-validation message before showing next step
                        micro_validations = [
                            "เก่งมากเลยนะคะ ✨",
                            "ค่อยๆ ทำได้ดีมากเลยค่ะ 💛",
                            "ทำได้ดีมากๆ เลยนะ 🌿",
                            "ปุยใจเห็นความตั้งใจของคุณเลยค่ะ ✨"
                        ]
                        import random
                        validation_msg = random.choice(micro_validations)
                        
                        flex_msg = get_practice_step_flex(active_practice, next_step)
                        # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                        line_bot_api.reply_message(ReplyMessageRequest(
                            # pyrefly: ignore [unexpected-keyword]
                            reply_token=reply_token,
                            messages=[
                                # pyrefly: ignore [missing-argument]
                                TextMessage(text=validation_msg),
                                # pyrefly: ignore [bad-argument-type, missing-argument, unexpected-keyword]
                                FlexMessage(alt_text=f"ขั้นตอนที่ {next_step}/{total_steps}", contents=FlexContainer.from_dict(flex_msg))
                            ]
                        ))
                        return
                    else:
                        # Diff Check
                        state["practice_step"] = total_steps + 1
                        save_db(user_id, state)
                        
                        flex_diff = get_diff_check_flex(active_practice, practice_details["diff_check_question"])
                        # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                        line_bot_api.reply_message(ReplyMessageRequest(
                            # pyrefly: ignore [unexpected-keyword]
                            reply_token=reply_token,
                            # pyrefly: ignore [missing-argument, unexpected-keyword]
                            messages=[FlexMessage(alt_text="หลังทำกิจกรรม", contents=FlexContainer.from_dict(flex_diff))]
                        ))
                        return

            if not is_score_response:
                if bot_reply_response:
                    bot_reply = bot_reply_response.text
                    if not bot_reply:
                        try:
                            # pyrefly: ignore [missing-attribute]
                            bot_reply = bot_reply_response.candidates[0].content.parts[0].text
                        except (IndexError, AttributeError, TypeError):
                            pass
                            
                if not bot_reply:
                    import random
                    fallback_options = [
                        "ขอโทษนะคะ ปุยใจมีเรื่องติดขัดนิดหน่อย แต่ปุยใจยังอยู่ตรงนี้เสมอ ลองส่งมาอีกทีได้เลยน้า ✨",
                        "ระบบอาจจะสะดุดนิดนึงน้า แต่ปุยใจยังรับฟังคุณอยู่นะคะ ลองพิมพ์ส่งมาอีกรอบได้เลยค่ะ 💛",
                        "เมื่อกี้ระบบขัดข้องไปนิดหน่อยค่ะ ลองส่งข้อความใหม่อีกครั้งน้า ปุยใจรอฟังอยู่เสมอเลย ✨"
                    ]
                    bot_reply = random.choice(fallback_options)

            bot_reply = re.sub(r'\[THEME:[A-Z]+\]', '', bot_reply).strip()
            state["history"].append({"role": "model", "text": bot_reply})
            state["history"] = trim_stored_history(state["history"])
            
            if any(kw in bot_reply for kw in ["คะแนน", "0-10", "ความหนัก"]):
                state["waiting_for_score"] = True

            if "ทำเสร็จแล้ว" in user_text:
                state["tr01_completed"] = True
            if "ตอนค่ำ" in user_text:
                state["homework_completed"] = True

            update_user_profile_if_needed(client, state)
            save_db(user_id, state)
            
            # Chunk bot reply into multiple short messages for natural LINE messaging flow
            chunks = chunk_response_into_short_messages(bot_reply, max_chunks=3)
            if chunks:
                # pyrefly: ignore [missing-argument]
                reply_messages = [TextMessage(text=c) for c in chunks]
            else:
                # pyrefly: ignore [missing-argument]
                reply_messages = [TextMessage(text=bot_reply)]

            # Override to Flex offer if practice is suggested
            if is_score_response and score_extracted is not None and score_extracted >= 5:
                practice_code = state.get("suggested_practice")
                if practice_code:
                    # pyrefly: ignore [unbound-name]
                    intro_text_for_card = m2 if 'm2' in locals() else None
                    flex_offer = get_practice_offer_flex(practice_code, intro_text_for_card)
                    if flex_offer:
                        reply_messages = []
                        if 'm1' in locals():
                            # pyrefly: ignore [missing-argument, unbound-name]
                            reply_messages.append(TextMessage(text=m1))
                        # pyrefly: ignore [bad-argument-type, missing-argument, unexpected-keyword]
                        reply_messages.append(FlexMessage(alt_text="ข้อเสนอแนะฝึกสติ ✨", contents=FlexContainer.from_dict(flex_offer)))
                        if 'm3' in locals():
                            # pyrefly: ignore [missing-argument, unbound-name]
                            reply_messages.append(TextMessage(text=m3))
            
            # Comfort Sticker
            sticker_msg = get_comfort_sticker_if_needed(
                user_text, 
                bot_reply, 
                user_sent_sticker=isinstance(event.message, StickerMessageContent)
            )
            if sticker_msg:
                # pyrefly: ignore [bad-argument-type]
                reply_messages.append(sticker_msg)
            
            # In-reply Case escalation check
            if "[TRANSFER_TO_HUMAN]" in bot_reply or "ถอดใจ" in bot_reply:
                bot_reply = bot_reply.replace("[TRANSFER_TO_HUMAN]", "").strip()
                pass_control_to_human(user_id)
                notify_admin_of_crisis(user_id, f"[ระบบประเมินส่งเคส] ข้อความผู้ใช้: {user_text}")
                # pyrefly: ignore [missing-argument]
                reply_messages = [TextMessage(text=bot_reply), TextMessage(text="🚨 [ระบบ]: ปุยใจกำลังส่งสายหาผู้เชี่ยวชาญ/แพทย์... โปรดรอสักครู่นะคะ ✨")]
            
            # Banner notification
            newly_completed = []
            if not was_tr01_completed and state.get("tr01_completed", False):
                newly_completed.append("breathing")
            if not was_hw_completed and state.get("homework_completed", False):
                newly_completed.append("homework")
                
                # Generate Daily Summary
                nickname = state.get("full_name", "ผู้ใช้งาน")
                daily_sum = get_daily_summary_text(state)
                
                # Save to user profile memory
                prof = state.get("user_profile") or ""
                state["user_profile"] = (str(prof) + f"\n- Day {state['day']} summary: {daily_sum}").strip()
                save_db(user_id, state)
                
                summary_msg = f"✨ สรุปกิจกรรมประจำวันสำหรับคุณ {nickname}:\n\n{daily_sum}"
                # pyrefly: ignore [bad-argument-type, missing-argument]
                reply_messages.append(TextMessage(text=summary_msg))
                
            if newly_completed:
                total_tasks = 3 if state["day"] in [1, 7] else 2
                completed_tasks = 0
                if state["day"] in [1, 7]:
                    if (state["day"] == 1 and state.get("d1_pre") is not None) or (state["day"] == 7 and state.get("d1_post") is not None):
                        completed_tasks += 1
                if state.get("tr01_completed", False):
                    completed_tasks += 1
                if state.get("homework_completed", False):
                    completed_tasks += 1
                    
                progress_text = f"เก่งมากเลยนะคะ วันนี้คุณทำกิจกรรมสำเร็จไป {completed_tasks} จาก {total_tasks} อย่างแล้วน้า ปุยใจภูมิใจในตัวคุณมากเลยค่ะ 🐱"
                # pyrefly: ignore [bad-argument-type, missing-argument]
                reply_messages.append(TextMessage(text=progress_text))

            # Dynamic Activities Triggering
            triggered_activity = None
            for kw in ACTIVITY_REGISTRY:
                if kw in bot_reply:
                    for module in ACTIVITY_REGISTRY[kw]:
                        if hasattr(module, 'check_trigger') and module.check_trigger(bot_reply, state, user_text):
                            triggered_activity = module
                            break
                    if triggered_activity:
                        break

            # pyrefly: ignore [unbound-name]
            if show_d1_pre:
                profile_name = ""
                try:
                    if line_bot_api:
                        profile = line_bot_api.get_profile(user_id)
                        profile_name = profile.display_name
                except Exception:
                    pass
                d1_url = get_d1_url(user_id, profile_name)
                # pyrefly: ignore [bad-argument-type, missing-argument, unexpected-keyword, unknown-name]
                reply_messages.append(FlexMessage(alt_text="แบบสอบถาม D1 (เริ่มต้น)", contents=FlexContainer.from_dict(get_d1_flex_message('', d1_url))))
                state["d1_pre_shown"] = True
                save_db(user_id, state)
            
            if state["d1_pre"]:
                profile_name = ""
                try:
                    if line_bot_api:
                        profile = line_bot_api.get_profile(user_id)
                        profile_name = profile.display_name
                except Exception:
                    pass
                d1_url = get_d1_url(user_id, profile_name)
                # pyrefly: ignore [bad-argument-type, missing-argument, unexpected-keyword, unknown-name]
                reply_messages.append(FlexMessage(alt_text="แบบสอบถาม D1 (หลังกิจกรรม)", contents=FlexContainer.from_dict(get_d1_flex_message('', d1_url))))
                save_db(user_id, state)
            elif triggered_activity:
                if triggered_activity.__name__.endswith("breathing"):
                    flex_msg = triggered_activity.generate_message(state, user_text, score=score_extracted)
                    reply_messages.append(flex_msg)
                    state["tr01_shown"] = True
                elif triggered_activity.__name__.endswith("night"):
                    flex_msg = triggered_activity.generate_message(state, user_text, bot_reply)
                    reply_messages.append(flex_msg)
                    state["homework_shown"] = True
                save_db(user_id, state)
            else:
                current_task = DAILY_TASKS.get(state["day"])
                if current_task and not state.get("homework_shown", False) and not state.get("homework_completed", False):
                    if state["conversation_turns"] >= 5 or state["day"] >= 7:
                        task_keywords = ["กิจกรรม", "การบ้าน", "ชวน", "ท้ายวัน"]
                        if state["day"] >= 7 or any(kw in bot_reply for kw in task_keywords):
                            flex_hw = get_homework_flex_message(state["day"] if state["day"] <= 7 else 7, current_task)
                            if flex_hw:
                                # pyrefly: ignore [bad-argument-type, missing-argument, unexpected-keyword]
                                reply_messages.append(FlexMessage(alt_text="กิจกรรมท้ายวัน", contents=FlexContainer.from_dict(flex_hw)))
                                state["homework_shown"] = True
                                save_db(user_id, state)
                            
            try:
                if line_bot_api and reply_messages:
                    # Send up to 5 messages in ONE free reply_message call (avoids consuming monthly LINE Push quota)
                    to_reply = reply_messages[:5]
                    # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                    line_bot_api.reply_message(ReplyMessageRequest(reply_token=reply_token, messages=to_reply))
            except Exception as r_err:
                print(f"⚠️ ReplyMessage failed ({r_err}). Attempting PushMessage fallback for user {user_id}...")
                try:
                    if line_bot_api and reply_messages:
                        # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                        line_bot_api.push_message(PushMessageRequest(to=user_id, messages=reply_messages[:5]))
                except Exception as p_err:
                    print(f"🚨 PushMessage fallback failed: {p_err}")
                    
        except Exception as e:
            print(f"🚨 process_user_message_task error: {e}")
            # pyrefly: ignore [unbound-name]
            if 'state' in locals() and state and isinstance(state, dict):
                if len(state.get("history", [])) > 0 and state["history"][-1]["role"] == "user":
                    state["history"].pop()
                    state["conversation_turns"] = max(0, state["conversation_turns"] - 1)
                    save_db(user_id, state)
                
                try:
                    # pyrefly: ignore [missing-argument, missing-attribute, unexpected-keyword]
                    line_bot_api.reply_message(ReplyMessageRequest(reply_token=reply_token, messages=[TextMessage(text="ขอโทษนะคะ ปุยใจมีเรื่องติดขัดนิดหน่อย แต่ปุยใจยังอยู่ตรงนี้เสมอนะ ลองส่งมาอีกทีได้เลยน้า ✨")]))
                except Exception:
                    pass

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
            print(f"🔒 [Double-Click Blocked] User clicked used button: {button_id}")
            try:
                # pyrefly: ignore [missing-argument, missing-attribute]
                line_bot_api.reply_message(ReplyMessageRequest(
                    # pyrefly: ignore [unexpected-keyword]
                    reply_token=reply_token,
                    # pyrefly: ignore [missing-argument]
                    messages=[TextMessage(text="ปุ่มนี้กดไปแล้วนะคะ ✨")]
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
            # pyrefly: ignore [missing-argument]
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
            # pyrefly: ignore [missing-argument]
            line_bot_api.reply_message(ReplyMessageRequest(
                # pyrefly: ignore [unexpected-keyword]
                reply_token=reply_token,
                # pyrefly: ignore [missing-argument]
                messages=[TextMessage(text="น้องปุยใจได้รับข้อมูลของคุณแล้วนะคะ 🌿 ปุยใจพร้อมรับฟังข้อความ รูปภาพ และเสียงเพื่อดูแลใจคุณได้เสมอนะคะ ✨")]
            ))
    except Exception as e:
        print(f"⚠️ handle_other_messages fallback error: {e}")
