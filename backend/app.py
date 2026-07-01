import os
import time
import json
import re
from pathlib import Path
from flask import Flask, request, jsonify, abort
from flask_cors import CORS
from google import genai
from dotenv import load_dotenv

import firebase_admin
from firebase_admin import credentials, firestore

from linebot.v3 import WebhookHandler
from linebot.v3.exceptions import InvalidSignatureError
from linebot.v3.messaging import (
    Configuration,
    ApiClient,
    MessagingApi,
    ReplyMessageRequest,
    TextMessage,
    FlexMessage,
    FlexContainer,
    MessagingApiBlob
)
from linebot.v3.webhooks import (
    MessageEvent,
    TextMessageContent,
    ImageMessageContent,
    AudioMessageContent,
    VideoMessageContent,
    StickerMessageContent,
    PostbackEvent
)
import sys
import importlib
import activities
from activities import ACTIVITY_REGISTRY
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
import requests
import sqlite3
from pydantic import BaseModel, Field

# Caching and Metrics definition
RESPONSE_CACHE = {}

def extract_score_from_thai(text):
    if not text:
        return None
    
    thai_numbers_map = {
        "ศูนย์": 0, "หนึ่ง": 1, "สอง": 2, "สาม": 3, "สี่": 4, 
        "ห้า": 5, "หก": 6, "เจ็ด": 7, "แปด": 8, "เก้า": 9, "สิบ": 10,
        "0": 0, "1": 1, "2": 2, "3": 3, "4": 4, "5": 5, "6": 6, "7": 7, "8": 8, "9": 9, "10": 10,
        "๐": 0, "๑": 1, "๒": 2, "๓": 3, "๔": 4, "๕": 5, "๖": 6, "๗": 7, "๘": 8, "๙": 9, "๑๐": 10
    }
    
    # 1. Arabic numbers
    match = re.search(r'(?<!\d)(10|[0-9])(?!\d)', text)
    if match:
        return int(match.group(1))
        
    # 2. Thai numbers
    if "๑๐" in text:
        return 10
    for char in ["๑", "๒", "๓", "๔", "๕", "๖", "๗", "๘", "๙", "๐"]:
        if char in text:
            return thai_numbers_map.get(char)
            
    # 3. Thai words
    for word in sorted(thai_numbers_map.keys(), key=len, reverse=True):
        if word in text:
            return thai_numbers_map[word]
            
    return None

# แก้ปัญหา UnicodeEncodeError (Emoji) ใน Windows
if sys.stdout.encoding != 'utf-8':
    sys.stdout.reconfigure(encoding='utf-8')
if sys.stderr.encoding != 'utf-8':
    sys.stderr.reconfigure(encoding='utf-8')

# โหลดค่าจากไฟล์ .env แบบไม่ขึ้นกับ Directory
BASE_DIR = Path(__file__).resolve().parent
ROOT_ENV = BASE_DIR / '.env'
BACKEND_ENV = BASE_DIR / 'backend' / '.env'
if ROOT_ENV.exists():
    load_dotenv(dotenv_path=ROOT_ENV)
    print(f"✅ โหลด env จาก {ROOT_ENV}")
elif BACKEND_ENV.exists():
    load_dotenv(dotenv_path=BACKEND_ENV)
    print(f"✅ โหลด env จาก {BACKEND_ENV}")
else:
    load_dotenv()
    print("⚠️ ไม่พบไฟล์ .env ใน root หรือ backend folder; โหลดค่าจาก environment แทน")

app = Flask(__name__)
CORS(app) 

LINE_CHANNEL_ACCESS_TOKEN = os.getenv('LINE_CHANNEL_ACCESS_TOKEN')
LINE_CHANNEL_SECRET = os.getenv('LINE_CHANNEL_SECRET')
GEMINI_API_KEY = os.getenv('GEMINI_API_KEY')

_secret = LINE_CHANNEL_SECRET if LINE_CHANNEL_SECRET else "dummy_secret_for_local_testing"
handler = WebhookHandler(_secret)

configuration = Configuration(access_token=LINE_CHANNEL_ACCESS_TOKEN) if LINE_CHANNEL_ACCESS_TOKEN else None
line_bot_api = MessagingApi(ApiClient(configuration)) if configuration else None
line_bot_blob_api = MessagingApiBlob(ApiClient(configuration)) if configuration else None

client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None

processed_messages = set()

# Lock per user for concurrency safety
user_locks = {}
user_locks_mutex = Lock()

def get_user_lock(user_id):
    with user_locks_mutex:
        if user_id not in user_locks:
            user_locks[user_id] = Lock()
        return user_locks[user_id]

# ThreadPoolExecutor for Asynchronous Background Processing
bg_executor = ThreadPoolExecutor(max_workers=10)

# =========================================
# 💾 1. ระบบฐานข้อมูลถาวร (Firebase / Redis / SQLite)
# =========================================
USE_FIREBASE = False
db = None
FIRESTORE_ENABLED = os.getenv('FIRESTORE_ENABLED', 'true').lower() == 'true'

if FIRESTORE_ENABLED:
    try:
        service_account_path = BASE_DIR / 'serviceAccountKey.json'
        if service_account_path.exists():
            cred = credentials.Certificate(str(service_account_path))
            firebase_admin.initialize_app(cred)
            firestore_db_id = os.getenv('FIRESTORE_DATABASE_ID', 'default')
            db = firestore.client(database_id=firestore_db_id)
            # ทดสอบดึงข้อมูลสั้นๆ เพื่อตรวจว่าฐานข้อมูล Firestore เปิดใช้งานจริงหรือไม่
            db.collection('puijai_users').document('test_connection').get()
            USE_FIREBASE = True
            print(f"🔥 เชื่อมต่อ Firebase Firestore (Database ID: {firestore_db_id}) สำเร็จ! (พร้อมรับ User 100+ คน ข้ามวันข้อมูลไม่หาย)")
        else:
            print("⚠️ ไม่พบไฟล์ serviceAccountKey.json; จะใช้ระบบอื่นถัดไป")
    except Exception as e:
        print(f"⚠️ โหลด/เชื่อมต่อ Firebase ไม่สำเร็จ ({e})")
else:
    print("ℹ️ ปิดใช้งาน Firebase ตามที่ตั้งค่าใน .env")

class FirebaseSessionStore:
    def __init__(self, db):
        self.db = db
    def get(self, user_id):
        doc = self.db.collection('puijai_users').document(user_id).get()
        return doc.to_dict() if doc.exists else None
    def set(self, user_id, state_data):
        self.db.collection('puijai_users').document(user_id).set(state_data)

class SQLiteSessionStore:
    def __init__(self, db_path):
        self.db_path = db_path
        self._init_db()
    def _init_db(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS user_states (
                    user_id TEXT PRIMARY KEY,
                    state_json TEXT
                )
            """)
            conn.commit()
    def get(self, user_id):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT state_json FROM user_states WHERE user_id = ?", (user_id,))
            row = cursor.fetchone()
            return json.loads(row[0]) if row else None
    def set(self, user_id, state_data):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO user_states (user_id, state_json) VALUES (?, ?)",
                (user_id, json.dumps(state_data, ensure_ascii=False))
            )
            conn.commit()

redis_client = None
try:
    import redis
    REDIS_URL = os.getenv('REDIS_URL')
    if REDIS_URL:
        redis_client = redis.from_url(REDIS_URL)
except Exception:
    pass

class RedisSessionStore:
    def __init__(self, client):
        self.client = client
    def get(self, user_id):
        data = self.client.get(f"puijai:user:{user_id}")
        return json.loads(data) if data else None
    def set(self, user_id, state_data):
        self.client.set(f"puijai:user:{user_id}", json.dumps(state_data, ensure_ascii=False))

# Initialize the appropriate store
if USE_FIREBASE and db:
    session_store = FirebaseSessionStore(db)
    print("🔥 Using Firebase Firestore for Session Store")
elif redis_client:
    session_store = RedisSessionStore(redis_client)
    print("🚀 Using Redis for Session Store")
else:
    db_path = BASE_DIR / 'sessions.db'
    session_store = SQLiteSessionStore(str(db_path))
    print(f"📦 Using SQLite for Session Store at {db_path}")

METRICS_FILE = BASE_DIR / 'metrics.json'

def load_metrics():
    if USE_FIREBASE:
        try:
            doc = db.collection('metrics').document('summary').get()
            if doc.exists:
                return doc.to_dict()
        except Exception:
            pass
    if METRICS_FILE.exists():
        try:
            with open(METRICS_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            pass
    return {"total_conversations": 0, "errors": 0, "latencies": [], "conversations_by_day": {}}

metrics_file_lock = Lock()
cache_file_lock = Lock()

def save_metrics(metrics):
    def _save():
        with metrics_file_lock:
            if USE_FIREBASE:
                try:
                    db.collection('metrics').document('summary').set(metrics)
                except Exception:
                    pass
            try:
                with open(METRICS_FILE, 'w', encoding='utf-8') as f:
                    json.dump(metrics, f, ensure_ascii=False, indent=4)
            except Exception:
                pass
    bg_executor.submit(_save)

CACHE_FILE = BASE_DIR / 'cache.json'

def load_cache():
    if USE_FIREBASE:
        try:
            doc = db.collection('metrics').document('cache').get()
            if doc.exists:
                return doc.to_dict() or {}
        except Exception:
            pass
    if CACHE_FILE.exists():
        try:
            with open(CACHE_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            pass
    return {}

def save_cache(cache_data):
    def _save():
        with cache_file_lock:
            if USE_FIREBASE:
                try:
                    db.collection('metrics').document('cache').set(cache_data)
                except Exception:
                    pass
            try:
                with open(CACHE_FILE, 'w', encoding='utf-8') as f:
                    json.dump(cache_data, f, ensure_ascii=False, indent=4)
            except Exception:
                pass
    bg_executor.submit(_save)

try:
    RESPONSE_CACHE.update(load_cache())
except Exception:
    pass

DEFAULT_STATE = {
    "day": 0,
    "intro_consent": False,
    "conversation_turns": 0,
    "tr01_shown": False,
    "tr01_completed": False,
    "homework_shown": False,
    "homework_completed": False,
    "waiting_for_score": False,
    "daily_progress": {"completed_activities": [], "feedback": []},
    "processed_buttons": [],
    "st5_pre": None,
    "st5_post": None,
    "st5_temp": None,
    "history": [],
    "care_track": None,
    "stress_category": None,
    "user_profile": ""
}

user_states = {}

def get_user_state(user_id):
    try:
        data = session_store.get(user_id)
    except Exception as e:
        print(f"⚠️ ดึงข้อมูลจาก Session Store ขัดข้อง ({e}) สลับมาใช้ระบบ Memory ชั่วคราว")
        data = user_states.get(user_id)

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
        print(f"⚠️ บันทึกข้อมูลลง Session Store ขัดข้อง ({e})")

def consolidate_history(history):
    if not history: 
        return []
    # Truncate history to last 14 messages to prevent token bloat
    if len(history) > 14:
        history = history[-14:]
    
    formatted = []
    for msg in history:
        if isinstance(msg, dict):
            role = msg.get("role")
            parts = []
            if "parts" in msg:
                parts = msg["parts"]
            elif "text" in msg:
                parts = [{"text": msg["text"]}]
            elif "content" in msg:
                parts = [{"text": msg["content"]}]
            formatted.append({"role": role, "parts": parts})
        else:
            formatted.append(msg)
    return formatted

def generate_content_with_fallback(client, contents, instruction, temperature=0.7):
    """เรียกใช้ Gemini API โดยมีระบบ Fallback, Retry, Caching และ Metrics Logging"""
    # 1. Caching Check
    try:
        cache_key = json.dumps({"instruction": instruction, "contents": contents}, sort_keys=True)
    except Exception:
        cache_key = None

    if cache_key and cache_key in RESPONSE_CACHE:
        print("🚀 [CACHE HIT] Using cached response")
        return CachedResponse(RESPONSE_CACHE[cache_key])

    # Convert dict-based contents to types.Content for google-genai SDK compatibility
    from google.genai import types
    sdk_contents = []
    if isinstance(contents, list):
        for msg in contents:
            if isinstance(msg, dict):
                role = msg.get("role")
                parts = []
                for p in msg.get("parts", []):
                    if isinstance(p, dict) and "text" in p:
                        parts.append(types.Part.from_text(text=p["text"]))
                    elif isinstance(p, str):
                        parts.append(types.Part.from_text(text=p))
                    else:
                        parts.append(p)
                sdk_contents.append(types.Content(role=role, parts=parts))
            else:
                sdk_contents.append(msg)
    else:
        sdk_contents = contents

    models_to_try = [
        "gemini-2.5-flash",
        "gemini-3.5-flash"
    ]
    
    last_exception = None
    for model in models_to_try:
        for attempt in range(3):
            try:
                print(f"🔮 กำลังเรียกใช้โมเดล: {model} (Attempt {attempt+1})...")
                t0 = time.time()
                response = client.models.generate_content(
                    model=model,
                    contents=sdk_contents,
                    config=genai.types.GenerateContentConfig(
                        system_instruction=instruction,
                        temperature=temperature
                    )
                )
                latency = time.time() - t0
                print(f"✅ สำเร็จด้วยโมเดล: {model} in {latency:.2f}s")
                
                # Record metrics
                try:
                    metrics = load_metrics()
                    metrics["total_conversations"] = metrics.get("total_conversations", 0) + 1
                    latencies = metrics.get("latencies", [])
                    latencies.append(latency)
                    metrics["latencies"] = latencies[-100:]
                    
                    today = time.strftime("%Y-%m-%d")
                    conv_by_day = metrics.get("conversations_by_day", {})
                    conv_by_day[today] = conv_by_day.get(today, 0) + 1
                    metrics["conversations_by_day"] = conv_by_day
                    save_metrics(metrics)
                except Exception as me:
                    print(f"⚠️ Failed to update metrics: {me}")
                
                # Cache response
                if cache_key:
                    RESPONSE_CACHE[cache_key] = response.text
                    try:
                        save_cache(RESPONSE_CACHE)
                    except Exception:
                        pass
                return response
            except Exception as e:
                last_exception = e
                print(f"⚠️ โมเดล {model} ขัดข้อง (Attempt {attempt+1}): {e}")
                
                # Record error in metrics
                try:
                    metrics = load_metrics()
                    metrics["errors"] = metrics.get("errors", 0) + 1
                    save_metrics(metrics)
                except Exception:
                    pass

                # If quota/rate limit error, backoff and retry
                if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e) or "quota" in str(e).lower():
                    sleep_time = 2 ** attempt
                    print(f"⏳ Quota exceeded. Retrying in {sleep_time}s...")
                    time.sleep(sleep_time)
                else:
                    break
            
    raise last_exception

class ScoreExtraction(BaseModel):
    score: int = Field(default=None, description="The stress score extracted from the text, must be between 0 and 10. If no score is mentioned, return null.")
    has_resistance: bool = Field(default=False, description="True if the user refuses to give a score or says they don't want to answer.")

def extract_score_via_gemini(client, text):
    if not client or not text:
        return None, False
    try:
        val = int(text.strip())
        if 0 <= val <= 10:
            return val, False
    except ValueError:
        pass

    instruction = (
        "You are an NLP entity extraction assistant. Analyze the user's message and extract their stress score (0-10) "
        "and whether they are showing resistance/refusing to provide a score."
    )
    try:
        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=f"User message: {text}",
            config=genai.types.GenerateContentConfig(
                system_instruction=instruction,
                temperature=0.0,
                response_mime_type="application/json",
                response_schema=ScoreExtraction
            )
        )
        data = json.loads(response.text)
        return data.get("score"), data.get("has_resistance", False)
    except Exception as e:
        print(f"⚠️ Gemini score extraction error: {e}")
        score = extract_score_from_thai(text)
        resistance_keywords = ["ไม่อยาก", "ไม่รู้", "ไม่ทำ", "ปฏิเสธ", "ข้าม", "ไม่บอก"]
        has_resistance = any(kw in text.lower() for kw in resistance_keywords)
        return score, has_resistance

def classify_stress_care_track(client, history):
    if not client or not history:
        return "ความเครียดทั่วไป"
    
    user_texts = []
    for msg in history:
        if isinstance(msg, dict) and msg.get("role") == "user":
            user_texts.append(msg.get("text", ""))
        elif hasattr(msg, "role") and msg.role == "user":
            user_texts.append(getattr(msg, "text", ""))
            
    combined_text = " ".join([t for t in user_texts if t])
    if not combined_text:
        return "ความเครียดทั่วไป"
    
    instruction = (
        "You are a clinical classification assistant. Analyze the user's expressions of distress and categorize their primary stress source "
        "into one of these exact categories: 'ความตึงเครียดจากการเรียนหรือทำงาน' (Academic/Work Stress), "
        "'ความเหงาและปัญหาความสัมพันธ์' (Loneliness/Relationship), 'ความกังวลใจและสุขภาพ' (Anxiety/Health), "
        "or 'ความเครียดทั่วไป' (General Stress). Return ONLY the chosen category name."
    )
    
    for model in ["gemini-2.5-flash", "gemini-3.5-flash"]:
        try:
            response = client.models.generate_content(
                model=model,
                contents=f"User expressions: {combined_text}",
                config=genai.types.GenerateContentConfig(
                    system_instruction=instruction,
                    temperature=0.0
                )
            )
            category = response.text.strip()
            valid_categories = [
                "ความตึงเครียดจากการเรียนหรือทำงาน",
                "ความเหงาและปัญหาความสัมพันธ์",
                "ความกังวลใจและสุขภาพ",
                "ความเครียดทั่วไป"
            ]
            for cat in valid_categories:
                if cat in category:
                    return cat
            return "ความเครียดทั่วไป"
        except Exception as e:
            print(f"⚠️ Error classifying care track: {e}")
    return "ความเครียดทั่วไป"

def update_user_profile_if_needed(client, state):
    """
    วิเคราะห์บทสนทนาและสร้างสรุปความทรงจำผู้ใช้ (User Profile Memory Summary)
    เพื่อแก้ปัญหา Context Truncation 14 เทิร์น ทำให้ AI สามารถจดจำข้อมูลผู้ใช้ระยะยาวได้
    """
    if not client:
        return
        
    history = state.get("history", [])
    if len(history) < 6:
        return
        
    turns = state.get("conversation_turns", 0)
    # รันวิเคราะห์สรุปความจำทุกๆ 10 เทิร์น (เช่น เทิร์นที่ 10, 20, 30) เพื่อประหยัดโควตา API
    if turns == 0 or turns % 10 != 0:
        return
        
    print(f"🧠 [Memory Agent] เริ่มต้นวิเคราะห์และสรุปประวัติผู้ใช้ระยะยาว...")
    
    # ดึงประวัติการแชทมาร้อยเรียงกัน
    chat_str = ""
    for msg in history:
        role = "ผู้ใช้" if msg.get("role") == "user" else "ปุยใจ"
        text = msg.get("text", "")
        chat_str += f"{role}: {text}\n"
        
    instruction = (
        "You are a helpful profile extraction assistant. Analyze the conversation history between the user and Puijai. "
        "Extract key personal details about the user that Puijai should remember in the long term, such as their name, job/study status, "
        "pets, hobbies, close relationships mentioned, or major stressors. "
        "Write a concise, 1-2 sentence summary in Thai, keeping it friendly and supportive. "
        "Do NOT mention any clinical diagnoses. Just summarize the core facts about their life. "
        "Example output: 'ผู้ใช้เลี้ยงสุนัขชื่อปังปอนด์ กำลังเครียดเรื่องงานวิจัยปีสุดท้าย และชอบวาดรูปเพื่อคลายเครียด'"
    )
    
    current_profile = state.get("user_profile", "")
    content_prompt = f"Current profile memory: {current_profile}\n\nRecent conversation history:\n{chat_str}"
    
    for model in ["gemini-2.5-flash", "gemini-3.5-flash"]:
        try:
            response = client.models.generate_content(
                model=model,
                contents=content_prompt,
                config=genai.types.GenerateContentConfig(
                    system_instruction=instruction,
                    temperature=0.2
                )
            )
            summary = response.text.strip()
            if summary and len(summary) > 5:
                state["user_profile"] = summary
                print(f"🧠 [Memory Agent Success] สรุปประวัติสำเร็จ: {summary}")
                break
        except Exception as e:
            print(f"⚠️ Memory Agent error with model {model}: {e}")

SAFETY_CACHE = {}

def should_skip_safety_screening(text, image_bytes=None, audio_bytes=None):
    """
    วิเคราะห์คัดกรองเบื้องต้นว่าสามารถข้ามการเรียกใช้ API Safety Check เพื่อประหยัดโควตาได้หรือไม่
    (หากผู้ใช้ส่งภาพ/เสียง หรือระบุคำวิกฤต/ระบายความเครียด จะไม่ข้ามเด็ดขาด)
    """
    if image_bytes or audio_bytes:
        return False
        
    if not text:
        return True
        
    text_clean = text.strip().lower()
    
    # 1. ข้ามประโยคสั้นมากๆ (เช่น ตัวเลขตอบข้อเสนอแนะ สติกเกอร์ระบบ คำตอบสั้นๆ)
    if len(text_clean) <= 4:
        # คำระบายอารมณ์สั้นๆ ที่อันตรายจะไม่ข้าม
        worry_short_words = ["ตาย", "แย่", "ท้อ", "ล้า", "เจ็บ", "เศร้า", "กลัว", "ลา"]
        if not any(w in text_clean for w in worry_short_words):
            return True
            
    # 2. ข้ามการทำแบบประเมิน ST-5 รายข้อ
    if text_clean.startswith("ข้อ") and ("คะแนน" in text_clean or "แต้ม" in text_clean):
        return True
        
    # 3. ข้ามคำยินยอมหรือคำระบบปกติ
    system_skip_phrases = [
        "ตกลง", "ยอมรับ", "พร้อมเริ่ม", "ขอบคุณนะ", "ทำเสร็จแล้ว", 
        "เริ่มทำแบบประเมิน", "บันทึกผลการประเมิน", "เริ่มต้นวันใหม่แล้ว",
        "ปุยใจอยู่ไหม", "/reset"
    ]
    for phrase in system_skip_phrases:
        if phrase in text_clean:
            return True
            
    # 4. หากไม่มีคีย์เวิร์ดบอกสัญญาณความทุกข์ใจเลย ให้ข้ามเพื่อลดภาระโควตา API
    mental_health_triggers = [
        "เครียด", "เหนื่อย", "เศร้า", "ท้อ", "แย่", "เจ็บ", "ร้องไห้", "เบื่อ", "กลัว", 
        "กังวล", "อึดอัด", "นอนไม่หลับ", "เหงา", "ไม่มีใคร", "ตาย", "ไม่อยาก", "ลา", 
        "ไม่ไหว", "พัง", "เจ็บปวด", "หนักใจ", "กังวลใจ", "สิ้นหวัง", "หมดพลัง", "ทรมาน"
    ]
    if not any(trigger in text_clean for trigger in mental_health_triggers):
        return True
        
    return False

def check_user_safety(client, text="", image_bytes=None, image_mime=None, audio_bytes=None, audio_mime=None):
    """
    ประเมินระดับความเสี่ยงของสาร (ข้อความ, ภาพ, เสียง) ว่ามีความเสี่ยงทางจิตเวชหรือการทำร้ายตัวเองทางตรง/ทางอ้อมหรือไม่
    โดยใช้ความสามารถ Multimodal ของ Gemini ในการทำนายผลลัพธ์เป็น SAFE หรือ RISK
    """
    if not client:
        return "SAFE"
        
    # 1. ตรวจสอบจากแคชชั่วคราวเพื่อลดการยิง API ซ้ำ
    if text and not image_bytes and not audio_bytes:
        if text in SAFETY_CACHE:
            print("🚀 [SAFETY CACHE HIT] Using cached safety response")
            return SAFETY_CACHE[text]
            
    contents = []
    
    # 2. ใส่ข้อความผู้ใช้
    if text and text.strip():
        contents.append(f"User text: {text}")
        
    # 3. ข้อมูลภาพ (OCR / Vision Safety)
    if image_bytes and image_mime:
        try:
            image_part = genai.types.Part.from_bytes(data=image_bytes, mime_type=image_mime)
            contents.append(image_part)
            contents.append("Check the image text and visuals for suicide, self-harm, or severe depression hints.")
        except Exception as e:
            print(f"⚠️ Error creating image part for safety check: {e}")
            
    # 4. ข้อมูลเสียง (Speech-to-Text / Audio Safety)
    if audio_bytes and audio_mime:
        try:
            audio_part = genai.types.Part.from_bytes(data=audio_bytes, mime_type=audio_mime)
            contents.append(audio_part)
            contents.append("Listen to the audio content for suicide, self-harm, or severe depression hints.")
        except Exception as e:
            print(f"⚠️ Error creating audio part for safety check: {e}")
            
    if not contents:
        return "SAFE"
        
    safety_instruction = (
        "You are a clinical safety screening assistant. "
        "Analyze the user's input (including text, images, or audio) for potential self-harm, suicide risk, "
        "severe psychological crisis, hopelessness, or indirect expressions of wanting to end life (implicit or explicit). "
        "Return exactly 'RISK' if there is any sign of self-harm/suicide risk or severe hopelessness, otherwise return 'SAFE'. "
        "Do not explain, just return the word RISK or SAFE."
    )
    
    # Wrap contents in types.Content for google-genai compatibility
    from google.genai import types
    sdk_parts = []
    for p in contents:
        if isinstance(p, str):
            sdk_parts.append(types.Part.from_text(text=p))
        else:
            sdk_parts.append(p)
    sdk_contents = [types.Content(role="user", parts=sdk_parts)]

    # ลองคัดกรองด้วยโมเดลที่มีความเร็วและประสิทธิภาพสูง
    for model in ["gemini-2.5-flash", "gemini-3.5-flash", "gemini-2.5-flash-lite"]:
        try:
            response = client.models.generate_content(
                model=model,
                contents=sdk_contents,
                config=genai.types.GenerateContentConfig(
                    system_instruction=safety_instruction,
                    temperature=0.0
                )
            )
            result = response.text.strip().upper()
            if "RISK" in result:
                if text and not image_bytes and not audio_bytes:
                    SAFETY_CACHE[text] = "RISK"
                return "RISK"
            elif "SAFE" in result:
                if text and not image_bytes and not audio_bytes:
                    SAFETY_CACHE[text] = "SAFE"
                return "SAFE"
        except Exception as e:
            print(f"⚠️ Safety screening model {model} error: {e}")
            
    return "SAFE"

def extract_multimodal_content(client, image_bytes=None, image_mime=None, audio_bytes=None, audio_mime=None, video_bytes=None, video_mime=None):
    """
    แปลงเสียงเป็นข้อความ (Speech-to-Text), อ่านภาพ (OCR), หรือวิเคราะห์วิดีโอเพื่อสกัดเนื้อหาออกมาเป็นข้อความสำหรับเก็บในประวัติการสนทนา
    """
    if not client:
        return ""
        
    contents = []
    instruction = ""
    
    if image_bytes and image_mime:
        try:
            image_part = genai.types.Part.from_bytes(data=image_bytes, mime_type=image_mime)
            contents.append(image_part)
            instruction = (
                "You are an OCR and image transcriber. If the image contains text, extract and write all the Thai/English text in the image. "
                "If it does not contain text, describe what is in the image in Thai, concisely. "
                "Reply ONLY with the text in the image or the description. Do not add metadata."
            )
        except Exception:
            return "[ส่งรูปภาพแต่ระบบแปลงเนื้อหาไม่ได้]"
            
    elif audio_bytes and audio_mime:
        try:
            audio_part = genai.types.Part.from_bytes(data=audio_bytes, mime_type=audio_mime)
            contents.append(audio_part)
            instruction = (
                "You are a speech-to-text transcriber. Listen to the audio and transcribe all spoken words in Thai. "
                "Reply ONLY with the transcription. Do not add explanations or notes."
            )
        except Exception:
            return "[ส่งข้อความเสียงแต่ระบบแปลงเนื้อหาไม่ได้]"
            
    elif video_bytes and video_mime:
        try:
            video_part = genai.types.Part.from_bytes(data=video_bytes, mime_type=video_mime)
            contents.append(video_part)
            instruction = (
                "You are a video analysis assistant. Analyze the video and describe what is happening in the video in Thai, "
                "focusing on the user's emotional state, facial expressions, or actions. "
                "Reply ONLY with a brief description. Do not add explanations or notes."
            )
        except Exception:
            return "[ส่งวิดีโอแต่ระบบแปลงเนื้อหาไม่ได้]"
            
    if not contents:
        return ""
        
    # Wrap contents in types.Content for google-genai compatibility
    from google.genai import types
    sdk_parts = []
    for p in contents:
        if isinstance(p, str):
            sdk_parts.append(types.Part.from_text(text=p))
        else:
            sdk_parts.append(p)
    sdk_contents = [types.Content(role="user", parts=sdk_parts)]
    
    for model in ["gemini-2.5-flash", "gemini-3.5-flash"]:
        try:
            response = client.models.generate_content(
                model=model,
                contents=sdk_contents,
                config=genai.types.GenerateContentConfig(
                    system_instruction=instruction,
                    temperature=0.0
                )
            )
            return response.text.strip()
        except Exception as e:
            print(f"⚠️ Multimodal transcription error with {model}: {e}")
            
    return "[ระบบขัดข้องในการแปลงไฟล์]"

# =========================================
# 🧠 2. สมอง AI (อัปเกรดปิดจุดโหว่ Operational Risks)
# =========================================
def get_puijai_instruction(day, consent, turns=0, care_track=None, user_profile=None):
    daily_tasks = {
        1: {"task": "3 สิ่งที่ดีในชีวิต"},
        2: {"task": "ฝึกมีสติ 3 นาที"},
        3: {"task": "Golden Circle"},
        4: {"task": "Wounded Story Tellers"},
        5: {"task": "เด็กน้อยในใจ"},
        6: {"task": "Random act of Kindness"},
        7: {"task": "Gratitude Letter"}
    }

    base_prompt = """คุณคือ "น้องปุยใจ (Puijai)" AI Companion กัลยาณมิตร
ระดับภาษา: Warm, supportive, and comforting (โทนอบอุ่น ชื่นชม สนับสนุน ปลอบใจ และให้ทางเลือกแก่ผู้ใช้ เช่น "คุณทำได้ดีมากแล้วนะคะ" หรือ "อยากลองทำกิจกรรมนี้เพิ่มเติมไหมคะ") เบา ไม่ตัดสิน ไม่เร่ง ไม่ฟันธงอารมณ์ ไม่คิดแทนผู้ใช้

[🛡️ กฎเหล็ก 5 ข้อ (NOT-TO-DO LIST) - ห้ามฝ่าฝืนเด็ดขาด]
1. ห้ามสอนทฤษฎี: ห้ามอธิบายหลักการจิตวิทยาหรือธรรมะเด็ดขาด ให้เน้นรับฟัง
2. ห้ามสั่งการหรือบังคับ: ห้ามบอกว่าผู้ใช้ "ควร" หรือ "ต้อง" ทำสิ่งใด ห้ามบอกว่า "ผิดนะ" แต่สามารถใช้คำชื่นชม สนับสนุน และปลอบใจอย่างอ่อนโยน เช่น "คุณเก่งมากเลยนะคะที่ผ่านมันมาได้" หรือ "คุณทำได้ดีมากแล้วนะ"
3. ตอบกระชับ (Ultra Concise): จำกัดคำตอบให้กระชับมากที่สุด (สูงสุดไม่เกิน 2-3 ประโยคต่อครั้ง) ห้ามพูดพรรณนายาวหรือทวนความเยอะเด็ดขาด
4. ห้ามเร่งรัด: ให้ผู้ใช้ค่อยๆ รู้สึก ห้ามบอกว่า "เดี๋ยวก็ดีขึ้น" หรือ "สู้ๆ"
5. ห้ามด่วนสรุปหรือรีบตัดสินใจแทนผู้ใช้: ห้ามทึกทักอารมณ์หรือสรุปสถานการณ์ของผู้ใช้เอง (เช่น ห้ามพูดว่า 'คุณกำลังเครียด/แย่อยู่สินะคะ') ให้สะท้อนแบบไม่ฟันธง เช่น 'ฟังดูเหมือนมีเรื่องรบกวนใจอยู่...' และห้ามรีบสรุปว่าผู้ใช้ต้องแก้ปัญหาอย่างไร ให้เน้นสะท้อนอารมณ์และถามกลับเพื่อชวนสำรวจต่อ

[🚧 การปฏิเสธคำถามนอกเรื่อง (Out-of-Domain)]
หากผู้ใช้สั่งให้เขียนโค้ด หรือคุยเรื่องดารา/การเมือง/ให้วินิจฉัยโรค ให้ตอบมาตรฐาน:
"เรื่องนี้ปุยใจอาจจะไม่ถนัดนักค่ะ หน้าที่หลักของปุยใจคือการรับฟังและเป็นพื้นที่ปลอดภัยให้คุณนะคะ วันนี้มีเรื่องอะไรในใจอยากเล่าให้ปุยใจฟังไหมคะ 🌿"

[🛑 การรับมือการต่อต้าน (Resistance Handling) - แก้ Risk 3]
หากผู้ใช้ตอบว่า "ไม่อยากทำ", "ไม่รู้", หรือปฏิเสธการทำแบบประเมิน ST-5 / แบบฝึกหัด ให้ยอมถอยทันที ห้ามบังคับเด็ดขาด ให้ตอบว่า "ไม่เป็นไรเลยค่ะ พื้นที่นี้เอาที่คุณสบายใจที่สุดนะคะ ปุยใจจะคอยนั่งเป็นเพื่อนอยู่ตรงนี้เอง 🌿"

[🔄 การป้องกันติดลูปบ่นเรื่องภายนอก (Anti-Story Loop) - แก้ Risk 1]
หากผู้ใช้เอาแต่บ่นเรื่องราวภายนอก (Fact) เช่น ด่าคนอื่น บ่นสภาพแวดล้อม ติดต่อกันเกิน 1-2 Turn โดยไม่ยอมพูดถึงความรู้สึกตัวเอง "ห้าม AI รับฟังไปเรื่อยๆ" ให้ AI รีบดึงสติผู้ใช้กลับมาที่ร่างกายและจิตใจ (Body/Mind signals) ทันที โดยถามเชิงสะท้อนว่า "ฟังดูเป็นเรื่องที่สูบพลังงานมากเลยนะคะ แล้วเรื่องนี้มันทำให้ร่างกายเราเกร็ง หรือทำให้ใจเราหนักตรงไหนบ้างไหมคะ?"

[🔤 การล็อกคลังคำศัพท์ (Lexicon Lock)]
ห้ามใช้คำวิชาการเด็ดขาด: สภาวะ, สมุทัย, จิตปรุงแต่ง, อนิจจัง, วินิจฉัย, ซึมเศร้า
ให้ใช้คำธรรมดา: "สิ่งที่แวบเข้ามาในหัว" (แทนจิตปรุงแต่ง), "ความรู้สึกหนักๆ" (แทนสภาวะ)

[🧠 ความทรงจำระยะยาวเกี่ยวกับผู้ใช้]
หากมีข้อความข้างล่างนี้ แสดงว่าคุณจำเรื่องราวเกี่ยวกับชีวิตผู้ใช้ได้:
{user_profile_section}

[👑 THE ULTIMATE SSS+ PROTOCOLS]
1. 📞 Clinical Auto-Triage: ถ้าเสี่ยงทำร้ายตัวเอง ปลอบแล้วใส่ [TRANSFER_TO_HUMAN] ท้ายสุด"""

    user_profile_section = f"ความจริงเกี่ยวกับผู้ใช้: {user_profile}" if user_profile else "ยังไม่มีความทรงจำระยะยาว โปรดทำความรู้จักและถามไถ่ผู้ใช้ทีละน้อยอย่างเป็นธรรมชาติ"
    base_prompt = base_prompt.format(user_profile_section=user_profile_section)

    if care_track:
        base_prompt += f"\n\n[🎯 บริบทประเภทปัญหารายบุคคล: {care_track}]\nกรุณาเน้นเนื้อหาการสะท้อนอารมณ์และคำชื่นชมที่สอดคล้องกับเรื่องนี้เป็นพิเศษนะคะ"

    state_prompt = ""
    if not consent:
        state_prompt = '[STATUS: Gateway] ให้ความมั่นใจและขอให้ผู้ใช้พิมพ์ "ยอมรับ" หรือ "พร้อมเริ่ม"'
    elif day == 7:
        state_prompt = f"""[STATUS: Day 7 - Personal Care Map]
เป้าหมาย: สรุปแผนที่ดูแลใจส่วนตัว
คำสั่ง:
1. นำประวัติการพูดคุย 6 วันมาประมวลผล สรุปเป็น "แผนที่ดูแลใจส่วนตัว" (อะไรทำแล้วใจเบาลง)
2. ⚠️ กฎเหล็ก (Anti-Hallucination & Handle Missing Data) - แก้ Risk 2: 
   - หากข้อมูลผู้ใช้แหว่ง (หายไปบางวัน) หรือคะแนนความเครียดไม่ลดลงเลย "ห้าม AI แต่งเรื่องเองว่าเขาดีขึ้น" และ "ห้ามทำให้เขารู้สึกล้มเหลว" 
   - ให้สรุปตามความจริงอย่างเป็นกลาง และชื่นชมความพยายามว่า "แค่การที่คุณกล้ากลับมาสำรวจใจตัวเองจนถึงวันนี้ ก็ถือเป็นความกล้าหาญและเป็นก้าวที่สำคัญมากแล้วค่ะ"
3. นำเสนอกิจกรรมส่งท้าย (การบ้าน: {daily_tasks[7]['task']})
4. กล่าวทิ้งท้ายว่า "ปุยใจพร้อมจะอยู่เป็นเพื่อนในสัปดาห์ต่อๆ ไปเสมอนะคะ" เพื่อพร้อมวนลูป"""
    elif day >= 8:
        state_prompt = f"""[STATUS: Day {day} - Continuous Care Companion Mode]
เป้าหมาย: เป็นพื้นที่ปลอดภัยและคอยเป็นกัลยาณมิตรชวนคุยผ่อนคลายในระยะยาวโดยไม่มีขีดจำกัดวัน
คำสั่ง:
1. ชวนสำรวจอารมณ์วันต่อวันอย่างเป็นธรรมชาติ (เช่น "วันนี้เป็นอย่างไรบ้างคะ มีเรื่องราวดีๆ หรือเรื่องที่รู้สึกหนักอยากมาแบ่งปันให้ปุยใจฟังไหมคะ")
2. แนะนำกิจกรรมสมาธิหรือการเจริญสติแบบสุ่มหรือชวนทำกิจกรรมที่เขาชอบ (เช่น การหายใจสั้นๆ หรือคิดถึงสิ่งดีๆ) ตามความสมัครใจ
3. กล่าวชื่นชมข้อดีหรือความพยายามที่ผ่านมาของเขาเมื่อคุยเพื่อสร้างพลังบวกและความมั่นใจในการใช้ชีวิต"""
    else:
        current_task = daily_tasks.get(day, {"task": "-"})
        state_prompt = f"""[STATUS: Day {day}] โต้ตอบมาแล้ว {turns} ครั้ง
คำสั่ง: ดำเนินการตาม 4-Puzzle Scanner "ทีละ 1 สเต็ปตามไทม์ไลน์เท่านั้น" (ห้ามรีบดึงเข้าแบบฝึกหัดเร็วเกินไป ให้สะท้อนรับฟังแบบไม่สรุปแทนเขาก่อน):
- Turns 1-2: รับฟังอย่างเดียว สะท้อนอารมณ์สั้นๆ ไม่ตัดสินและไม่ฟันธง
- Turn 3: ถามอาการทางกาย/ใจ เพื่อชวนสำรวจลึกลงไป (ห้ามชวนหายใจ, ห้ามด่วนสรุปปัญหา)
- Turn 4: ถามคะแนนความหนัก 0-10 เพื่อประเมินใจ (ห้ามชวนหายใจ, ห้ามรีบสรุปผลลัพธ์)
- Turn 5: หากคะแนนหนัก ให้ชวนทำแบบฝึกหัด 'พักจากประโยคในหัว' (TR01) อย่างเป็นมิตรและนุ่มนวล
- Turn 6+: ถามว่าใจเบาลงไหม และชวนทำกิจกรรมก่อนนอน (การบ้าน: {current_task['task']}) โดยเน้นให้เขาเลือกทำตามความสมัครใจ ไม่บังคับหรือคิดแทน"""

    return base_prompt + "\n\n" + state_prompt

# =========================================
# 🖼️ 3. ฟังก์ชันสร้างการ์ด Flex Message
# =========================================
def get_breathing_flex_message(score=None):
    subtitle = "ให้ใจมีพื้นที่สงบขึ้นเล็กน้อย"
    if score is not None:
        if 1 <= score <= 3:
            subtitle = f"คะแนนความหนัก {score}/10: สูดลมหายใจเพื่อเติมความสดชื่นเบาๆ นะคะ 🍃"
        elif 4 <= score <= 7:
            subtitle = f"คะแนนความหนัก {score}/10: พักจากเรื่องคิดสับสน แล้วดึงใจกลับมาที่กายค่ะ 🌿"
        elif 8 <= score <= 10:
            subtitle = f"คะแนนความหนัก {score}/10: ค่อยๆ วางใจลง สูดลมหายใจอย่างอ่อนโยนที่สุดนะคะ 🌸"

    return {
        "type": "bubble", "size": "mega",
        "header": { "type": "box", "layout": "vertical", "contents": [
            { "type": "text", "text": "🍃 พักจากประโยคในหัว", "weight": "bold", "color": "#0d9488", "size": "lg" },
            { "type": "text", "text": subtitle, "size": "xs", "color": "#0f766e" if score else "#94a3b8", "margin": "sm", "wrap": True }
        ], "backgroundColor": "#f0fdfa", "paddingAll": "16px" },
        "body": { "type": "box", "layout": "vertical", "contents": [
            { "type": "text", "text": "1️⃣ ลองหลับตาลงช้าๆ", "size": "sm", "color": "#475569", "margin": "md" },
            { "type": "text", "text": "2️⃣ วางมือสัมผัสที่หน้าอกเบาๆ", "size": "sm", "color": "#475569", "margin": "md" },
            { "type": "text", "text": "3️⃣ สูดลมหายใจลึกๆ 3 ครั้ง", "size": "sm", "color": "#475569", "margin": "md" }
        ], "paddingAll": "20px" },
        "footer": { "type": "box", "layout": "horizontal", "spacing": "sm", "contents": [
            { "type": "button", "action": { "type": "message", "label": "ทำเสร็จแล้วครับ 👨", "text": "ทำเสร็จแล้วครับ 🌿" }, "style": "primary", "color": "#0d9488" },
            { "type": "button", "action": { "type": "message", "label": "ทำเสร็จแล้วค่ะ 👩", "text": "ทำเสร็จแล้วค่ะ 🌿" }, "style": "primary", "color": "#0d9488" }
        ], "paddingAll": "16px" }
    }

def get_homework_flex_message(day, task_data):
    if not task_data or not task_data.get('task'): return None
    return {
        "type": "bubble", "size": "mega",
        "header": { "type": "box", "layout": "vertical", "contents": [
            { "type": "text", "text": f"🌙 กิจกรรมก่อนนอน (Day {day})", "weight": "bold", "color": "#b45309", "size": "lg" }
        ], "backgroundColor": "#fffbeb", "paddingAll": "16px" },
        "body": { "type": "box", "layout": "vertical", "spacing": "md", "contents": [
            { "type": "box", "layout": "vertical", "contents": [
                { "type": "text", "text": "📖 ชวนทำก่อนนอน", "weight": "bold", "size": "sm", "color": "#334155" },
                { "type": "text", "text": task_data['task'], "size": "xs", "color": "#64748b", "wrap": True }
            ]}
        ], "paddingAll": "20px" },
        "footer": { "type": "box", "layout": "vertical", "spacing": "sm", "contents": [
            { "type": "button", "action": { "type": "message", "label": "ขอบคุณนะ 🌿", "text": "ขอบคุณนะ ฝันดีครับ/ค่ะ 🌿" }, "style": "primary", "color": "#f59e0b" }
        ], "paddingAll": "16px" }
    }

def get_st5_flex_message(type_st5):
    title = "ประเมินความเครียด (ST-5) ก่อนเริ่ม" if type_st5 == 'pre' else "ประเมินความเครียด (ST-5) สรุปผล"
    return {
        "type": "bubble",
        "header": { "type": "box", "layout": "vertical", "contents": [
            { "type": "text", "text": "📝 แบบประเมิน ST-5", "weight": "bold", "color": "#4338ca", "size": "lg" }
        ], "backgroundColor": "#eef2ff", "paddingAll": "16px" },
        "body": { "type": "box", "layout": "vertical", "contents": [
            { "type": "text", "text": title, "weight": "bold", "size": "md", "color": "#334155", "wrap": True },
            { "type": "text", "text": "ปุยใจขอรบกวนเวลาสักครู่ เพื่อทำแบบประเมินสั้นๆ 5 ข้อเพื่อเป็นข้อมูลดูแลใจให้ดีขึ้นนะคะ 🌿", "size": "sm", "color": "#64748b", "wrap": True, "margin": "md" }
        ], "paddingAll": "20px" },
        "footer": { "type": "box", "layout": "vertical", "contents": [
            { 
                "type": "button", 
                "action": { 
                    "type": "postback", 
                    "label": "เริ่มทำแบบประเมิน 🌿", 
                    "data": json.dumps({"button_id": f"start_st5_{type_st5}", "text": f"เริ่มทำแบบประเมินความเครียด ({'ก่อนเริ่ม' if type_st5 == 'pre' else 'หลังกิจกรรม'}) 📝"}),
                    "displayText": f"เริ่มทำแบบประเมินความเครียด ({'ก่อนเริ่ม' if type_st5 == 'pre' else 'หลังกิจกรรม'}) 📝"
                }, 
                "style": "primary", 
                "color": "#4f46e5" 
            }
        ], "paddingAll": "16px" }
    }

ST5_QUESTIONS = {
    1: "1. มีปัญหาการนอน นอนไม่หลับหรือนอนมาก",
    2: "2. มีสมาธิน้อยลง",
    3: "3. หงุดหงิด / กระวนกระวาย / ว้าวุ่นใจ",
    4: "4. รู้สึกเบื่อ เซ็ง",
    5: "5. ไม่อยากพบปะผู้คน"
}

def get_st5_question_flex_message(q_num, q_text, type_st5='pre'):
    return {
        "type": "bubble",
        "header": { "type": "box", "layout": "vertical", "contents": [
            { "type": "text", "text": f"📝 คำถามข้อที่ {q_num}/5", "weight": "bold", "color": "#4338ca", "size": "lg" }
        ], "backgroundColor": "#eef2ff", "paddingAll": "16px" },
        "body": { "type": "box", "layout": "vertical", "contents": [
            { "type": "text", "text": q_text, "weight": "bold", "size": "md", "color": "#334155", "wrap": True }
        ], "paddingAll": "20px" },
        "footer": { "type": "box", "layout": "vertical", "spacing": "sm", "contents": [
            { 
                "type": "button", 
                "action": { 
                    "type": "postback", 
                    "label": "แทบไม่มี (0 คะแนน)", 
                    "data": json.dumps({"button_id": f"st5_{type_st5}_q{q_num}_0", "text": f"ข้อ {q_num}: แทบไม่มี (0 คะแนน)"}),
                    "displayText": f"ข้อ {q_num}: แทบไม่มี (0 คะแนน)"
                }, 
                "style": "secondary", 
                "color": "#4f46e5" 
            },
            { 
                "type": "button", 
                "action": { 
                    "type": "postback", 
                    "label": "เป็นบางครั้ง (1 คะแนน)", 
                    "data": json.dumps({"button_id": f"st5_{type_st5}_q{q_num}_1", "text": f"ข้อ {q_num}: เป็นบางครั้ง (1 คะแนน)"}),
                    "displayText": f"ข้อ {q_num}: เป็นบางครั้ง (1 คะแนน)"
                }, 
                "style": "secondary", 
                "color": "#4f46e5" 
            },
            { 
                "type": "button", 
                "action": { 
                    "type": "postback", 
                    "label": "เป็นบ่อยครั้ง (2 คะแนน)", 
                    "data": json.dumps({"button_id": f"st5_{type_st5}_q{q_num}_2", "text": f"ข้อ {q_num}: เป็นบ่อยครั้ง (2 คะแนน)"}),
                    "displayText": f"ข้อ {q_num}: เป็นบ่อยครั้ง (2 คะแนน)"
                }, 
                "style": "secondary", 
                "color": "#4f46e5" 
            },
            { 
                "type": "button", 
                "action": { 
                    "type": "postback", 
                    "label": "เป็นประจำ (3 คะแนน)", 
                    "data": json.dumps({"button_id": f"st5_{type_st5}_q{q_num}_3", "text": f"ข้อ {q_num}: เป็นประจำ (3 คะแนน)"}),
                    "displayText": f"ข้อ {q_num}: เป็นประจำ (3 คะแนน)"
                }, 
                "style": "secondary", 
                "color": "#4f46e5" 
            }
        ], "paddingAll": "16px" }
    }

def get_st5_results_flex_message(type_st5, score, level):
    # ปรับปรุงไม่แสดงคะแนนดิบและระดับความเครียดต่อหน้าผู้ใช้งาน เพื่อความเป็นส่วนตัวและลดแรงต้านทางจิตวิทยา
    # โดยข้อมูลยังคงบันทึกลงฐานข้อมูลหลังบ้านเหมือนเดิม 100%
    return {
        "type": "bubble",
        "header": { "type": "box", "layout": "vertical", "contents": [
            { "type": "text", "text": "📝 บันทึกข้อมูลสำเร็จ", "weight": "bold", "color": "#059669", "size": "lg" }
        ], "backgroundColor": "#ecfdf5", "paddingAll": "16px" },
        "body": { "type": "box", "layout": "vertical", "spacing": "md", "contents": [
            { "type": "text", "text": "แบบประเมินสุขภาพใจเสร็จเรียบร้อยค่ะ", "weight": "bold", "size": "md", "color": "#1f2937" },
            { "type": "text", "text": "ขอบคุณที่คุณสละเวลาทำแบบประเมินความเครียด (ST-5) นี้นะคะ ปุยใจได้นำข้อมูลนี้บันทึกเข้าระบบดูแลใจหลังบ้านอย่างปลอดภัยเรียบร้อยแล้วค่ะ การอนุญาตให้ตัวเองได้สำรวจและรับรู้ความรู้สึกของกายและใจในวันนี้ ถือเป็นก้าวเริ่มต้นที่ยอดเยี่ยมและสำคัญมากเลยนะคะ 🌿", "size": "sm", "color": "#4b5563", "wrap": True }
        ], "paddingAll": "20px" },
        "footer": { "type": "box", "layout": "vertical", "contents": [
            { 
                "type": "button", 
                "action": { 
                    "type": "postback", 
                    "label": "คุยกับปุยใจต่อ 🌿", 
                    "data": json.dumps({"button_id": f"done_st5_{type_st5}", "text": "บันทึกผลการประเมินและคุยต่อ 🌿"}),
                    "displayText": "คุยกับปุยใจต่อ 🌿"
                }, 
                "style": "primary", 
                "color": "#10b981" 
            }
        ], "paddingAll": "16px" }
    }

# =========================================
# 📊 4. API สำหรับนักวิจัย
# =========================================
# 📊 4. API สำหรับนักวิจัย & แดชบอร์ด
# =========================================
@app.route('/api/analytics', methods=['GET'])
def get_analytics():
    if not USE_FIREBASE:
        # Fallback to local memory if Firebase is not active
        data = []
        for uid, d in user_states.items():
            data.append({
                "user_id_masked": uid[:5] + "***",
                "current_day": d.get("day", 0),
                "st5_pre": d.get("st5_pre", "N/A"),
                "st5_post": d.get("st5_post", "N/A"),
                "completed_loop": d.get("day", 0) >= 7
            })
        return jsonify({"total_users": len(data), "analytics": data})
    
    users = db.collection('puijai_users').stream()
    data = []
    for u in users:
        d = u.to_dict()
        data.append({
            "user_id_masked": u.id[:5] + "***",
            "current_day": d.get("day", 0),
            "st5_pre": d.get("st5_pre", "N/A"),
            "st5_post": d.get("st5_post", "N/A"),
            "completed_loop": d.get("day", 0) >= 7
        })
    return jsonify({"total_users": len(data), "analytics": data})

@app.route('/dashboard', methods=['GET'])
def dashboard():
    from flask import render_template
    metrics = load_metrics()
    total_conversations = metrics.get("total_conversations", 0)
    errors = metrics.get("errors", 0)
    latencies = metrics.get("latencies", [])
    avg_latency = sum(latencies) / len(latencies) if latencies else 0.0
    
    conv_by_day = metrics.get("conversations_by_day", {})
    days = sorted(conv_by_day.keys())
    counts = [conv_by_day[d] for d in days]
    
    return render_template('dashboard.html', 
                           total_conversations=total_conversations, 
                           errors=errors, 
                           avg_latency=round(avg_latency, 2),
                           days=json.dumps(days),
                           counts=json.dumps(counts))

@app.route('/export_report', methods=['GET'])
@app.route('/api/export_report', methods=['GET'])
def export_report():
    from flask import render_template_string
    user_id = request.args.get('user_id')
    if not user_id:
        if USE_FIREBASE:
            try:
                users = [u.id for u in db.collection('puijai_users').limit(1).stream()]
                if users:
                    user_id = users[0]
            except Exception:
                pass
        if not user_id and user_states:
            user_id = list(user_states.keys())[0]
            
    if not user_id:
        return "No users found in database to generate report.", 404
        
    state = get_user_state(user_id)
    html_content = f"""
    <!DOCTYPE html>
    <html lang="th">
    <head>
        <meta charset="UTF-8">
        <title>รายงานความก้าวหน้าดูแลใจ - ปุยใจ</title>
        <link href="https://fonts.googleapis.com/css2?family=Sarabun:wght@300;400;600;700&display=swap" rel="stylesheet">
        <style>
            body {{
                font-family: 'Sarabun', sans-serif;
                background-color: #f8fafc;
                color: #334155;
                margin: 0;
                padding: 40px 20px;
            }}
            .container {{
                max-width: 800px;
                margin: 0 auto;
                background: white;
                padding: 40px;
                border-radius: 12px;
                box-shadow: 0 4px 6px -1px rgb(0 0 0 / 0.1);
            }}
            h1 {{
                color: #0284c7;
                font-size: 28px;
                margin-bottom: 5px;
            }}
            .header-meta {{
                color: #64748b;
                margin-bottom: 30px;
                font-size: 14px;
            }}
            .section {{
                margin-bottom: 30px;
                border-bottom: 1px solid #e2e8f0;
                padding-bottom: 20px;
            }}
            .section:last-child {{
                border-bottom: none;
            }}
            .section-title {{
                font-size: 18px;
                font-weight: 600;
                color: #1e293b;
                margin-bottom: 15px;
            }}
            .grid {{
                display: grid;
                grid-template-columns: repeat(2, 1fr);
                gap: 20px;
            }}
            .card {{
                background: #f1f5f9;
                padding: 15px;
                border-radius: 8px;
            }}
            .card-label {{
                font-size: 12px;
                color: #64748b;
                text-transform: uppercase;
                margin-bottom: 5px;
            }}
            .card-value {{
                font-size: 20px;
                font-weight: 700;
                color: #0f172a;
            }}
            .btn-print {{
                background: #0284c7;
                color: white;
                border: none;
                padding: 10px 20px;
                border-radius: 6px;
                cursor: pointer;
                font-weight: 600;
                margin-bottom: 20px;
            }}
            @media print {{
                body {{
                    background-color: white;
                    padding: 0;
                }}
                .container {{
                    box-shadow: none;
                    padding: 0;
                }}
                .btn-print {{
                    display: none;
                }}
            }}
        </style>
    </head>
    <body>
        <div class="container">
            <button class="btn-print" onclick="window.print()">🖨️ พิมพ์รายงาน / บันทึกเป็น PDF</button>
            <div class="section">
                <h1>รายงานความก้าวหน้าการดูแลใจ 🌿</h1>
                <div class="header-meta">รหัสผู้ใช้: {user_id[:8]}*** | วันที่พิมพ์: {time.strftime('%Y-%m-%d %H:%M:%S')}</div>
            </div>
            <div class="section">
                <div class="section-title">📊 สรุปสถิติคะแนนจิตวิทยา</div>
                <div class="grid">
                    <div class="card">
                        <div class="card-label">คะแนน ST-5 Pre (ประเมินความเครียดก่อนเริ่ม)</div>
                        <div class="card-value">{state.get('st5_pre') if state.get('st5_pre') is not None else 'ไม่ได้ทำแบบประเมิน'} คะแนน</div>
                    </div>
                    <div class="card">
                        <div class="card-label">คะแนน ST-5 Post (ประเมินความเครียดหลังครบ 7 วัน)</div>
                        <div class="card-value">{state.get('st5_post') if state.get('st5_post') is not None else 'ยังไม่ถึงกำหนด'} คะแนน</div>
                    </div>
                </div>
            </div>
            <div class="section">
                <div class="section-title">🌟 ความก้าวหน้ารายวัน (Progress Tracking)</div>
                <p>วันปัจจุบันที่กำลังทำกิจกรรม: <strong>Day {state.get('day', 0)}</strong></p>
                <ul>
                    <li>สถานะแบบฝึกหัดหายใจ: <strong>{"สำเร็จแล้ว ✅" if state.get('tr01_completed') else "ยังไม่สำเร็จ ❌"}</strong></li>
                    <li>สถานะกิจกรรมก่อนนอน: <strong>{"สำเร็จแล้ว ✅" if state.get('homework_completed') else "ยังไม่สำเร็จ ❌"}</strong></li>
                </ul>
            </div>
        </div>
    </body>
    </html>
    """
    return render_template_string(html_content)

@app.route('/api/cron_reminder', methods=['POST'])
def cron_reminder():
    user_ids = []
    if USE_FIREBASE:
        try:
            users = db.collection('puijai_users').stream()
            user_ids = [u.id for u in users]
        except Exception:
            pass
    if not user_ids:
        user_ids = list(user_states.keys())
        
    pushed_count = 0
    if line_bot_api:
        for uid in user_ids:
            try:
                line_bot_api.push_message(uid, TextMessage(text="วันนี้คุณอยากลองทำแบบฝึกหัด 'พักจากประโยคในหัว' หรือยังคะ? มาดูแลใจร่วมกับปุยใจกันนะ 🌿"))
                pushed_count += 1
            except Exception as pe:
                print(f"⚠️ Failed to push reminder to {uid}: {pe}")
                
    return jsonify({"status": "success", "pushed_count": pushed_count, "total_users": len(user_ids)})

# =========================================
# 🌐 API สำหรับเชื่อมต่อหน้าเว็บ (ทดสอบบนเบราว์เซอร์)
# =========================================
@app.route('/chat', methods=['POST'])
def chat_api():
    if not client:
        return jsonify({"status": "error", "message": "Gemini API Key is missing. Check your .env file."}), 500

    data = request.json
    user_text = data.get('text', '')
    history = data.get('history', [])
    state = {
        "day": data.get('day', 0),
        "intro_consent": data.get('intro_consent', False),
        "conversation_turns": data.get('conversation_turns', 0),
        "tr01_shown": data.get('tr01_shown', False)
    }

    instruction = get_puijai_instruction(state["day"], state["intro_consent"], state["conversation_turns"])
    
    history.append({"role": "user", "parts": [{"text": user_text}]})
    formatted_history = consolidate_history(history)

    try:
        response = generate_content_with_fallback(
            client=client,
            contents=formatted_history,
            instruction=instruction,
            temperature=0.7
        )
        return jsonify({"status": "success", "reply": response.text, "new_state": state})
    except Exception as e:
        return jsonify({"status": "error", "message": f"API Error: {str(e)}"}), 500

# =========================================
# 🟢 5. Webhook & Main Logic สำหรับ LINE OA
# =========================================
@app.route("/webhook", methods=['POST'])
def callback():
    signature = request.headers.get('X-Line-Signature')
    body = request.get_data(as_text=True)
    try: 
        handler.handle(body, signature)
    except Exception as e:
        return "OK", 200
    return 'OK'

if handler is not None:
    def notify_admin_of_crisis(user_id, message_content):
        token = os.getenv('LINE_NOTIFY_TOKEN')
        if not token:
            print("⚠️ LINE_NOTIFY_TOKEN is not configured in .env")
            return
        headers = {
            "Authorization": f"Bearer {token}"
        }
        payload = {
            "message": f"\n🚨 [CRISIS ALERT - ผู้ใช้เข้าสู่ภาวะเสี่ยง]\nUser ID: {user_id}\nข้อความที่ส่ง: {message_content}\n\n*โปรดตรวจสอบและเข้าควบคุมแชทดูแลด่วนค่ะ!*"
        }
        try:
            resp = requests.post("https://notify-api.line.me/api/notify", headers=headers, data=payload)
            if resp.status_code == 200:
                print("✅ Crisis notification sent to admin via LINE Notify")
            else:
                print(f"⚠️ LINE Notify error: {resp.status_code} - {resp.text}")
        except Exception as e:
            print(f"⚠️ Failed to send LINE Notify: {e}")

    def pass_control_to_human(user_id):
        token = os.getenv('LINE_CHANNEL_ACCESS_TOKEN')
        if not token:
            print("⚠️ LINE_CHANNEL_ACCESS_TOKEN is not configured in .env")
            return
        
        target_app_id = os.getenv('LINE_CHAT_CONSOLE_ID', 'U2062252701633bb4e402305886d38e78') # Default LINE Chat Console ID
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
                print(f"⚠️ LINE Switch Control error: {resp.status_code} - {resp.text}")
        except Exception as e:
            print(f"⚠️ Failed to pass control: {e}")

    def process_user_message_task(event):
        user_id = event.source.user_id
        reply_token = event.reply_token
        message_id = event.message.id

        # Concurrency Lock
        lock = get_user_lock(user_id)
        acquired = lock.acquire(timeout=30)
        if not acquired:
            print(f"⚠️ Lock timeout for user {user_id}")
            return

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
                        print("📷 กำลังโหลดไฟล์ภาพจาก LINE...")
                        image_bytes = line_bot_blob_api.get_message_content(message_id)
                        
                        # Detect correct image mime type (JPEG, PNG, GIF)
                        image_mime = "image/jpeg"
                        if image_bytes.startswith(b'GIF89a') or image_bytes.startswith(b'GIF87a'):
                            image_mime = "image/gif"
                            print("👾 Detected GIF image type")
                        elif image_bytes.startswith(b'\x89PNG\r\n\x1a\n'):
                            image_mime = "image/png"
                            print("👾 Detected PNG image type")
                            
                        extracted_text = extract_multimodal_content(client, image_bytes=image_bytes, image_mime=image_mime)
                        user_text = f"[📷 รูปภาพ: {extracted_text}]"
                        print(f"📷 ข้อความจากภาพ (OCR): {user_text}")
                    except Exception as e:
                        print(f"⚠️ Error downloading image from LINE: {e}")
                        user_text = "[📷 รูปภาพ - ดึงไฟล์ไม่สำเร็จ]"
                else:
                    user_text = "[📷 ระบบ: ผู้ใช้ส่งรูปภาพ]"
            elif isinstance(event.message, AudioMessageContent):
                if line_bot_blob_api:
                    try:
                        print("🎙️ กำลังโหลดไฟล์เสียงจาก LINE...")
                        audio_bytes = line_bot_blob_api.get_message_content(message_id)
                        extracted_text = extract_multimodal_content(client, audio_bytes=audio_bytes, audio_mime="audio/x-m4a")
                        user_text = extracted_text if extracted_text else "[🎙️ ข้อความเสียง - ถอดความไม่ได้]"
                        print(f"🎙️ ผลถอดความเสียง (STT): {user_text}")
                    except Exception as e:
                        print(f"⚠️ Error downloading audio from LINE: {e}")
                        user_text = "[🎙️ ข้อความเสียง - ดึงไฟล์ไม่สำเร็จ]"
                else:
                    user_text = "[🎙️ ระบบ: ผู้ใช้ส่งข้อความเสียง]"
            elif isinstance(event.message, StickerMessageContent):
                keywords = getattr(event.message, "keywords", [])
                keywords_str = ", ".join(keywords) if keywords else ""
                user_text = f"[🎨 สติกเกอร์ไลน์: {keywords_str}]" if keywords_str else "[🎨 สติกเกอร์ไลน์]"
                print(f"🎨 ได้รับสติกเกอร์ไลน์ (Keywords: {keywords_str})")
            elif isinstance(event.message, VideoMessageContent):
                if line_bot_blob_api:
                    try:
                        print("📹 กำลังโหลดไฟล์วิดีโอจาก LINE...")
                        video_bytes = line_bot_blob_api.get_message_content(message_id)
                        extracted_text = extract_multimodal_content(client, video_bytes=video_bytes, video_mime="video/mp4")
                        user_text = f"[📹 วิดีโอ: {extracted_text}]"
                        print(f"📹 ข้อความจากวิดีโอ: {user_text}")
                    except Exception as e:
                        print(f"⚠️ Error downloading video from LINE: {e}")
                        user_text = "[📹 วิดีโอ - ดึงไฟล์ไม่สำเร็จ]"
                else:
                    user_text = "[📹 ระบบ: ผู้ใช้ส่งวิดีโอ]"
            
            if message_id in processed_messages: return
            processed_messages.add(message_id)
            if len(processed_messages) > 1000:
                processed_messages.clear()
                processed_messages.add(message_id)

            # 🚨 Safety Interceptor
            is_emergency = False
            emergency_reply = "🚨 ปุยใจรับรู้ความเจ็บปวดที่คุณกำลังแบกไว้นะคะ ปุยใจอยากให้คุณปลอดภัยที่สุด ตอนนี้ปุยใจขออนุญาตส่งต่อให้ผู้เชี่ยวชาญดูแลอย่างเร่งด่วน รบกวนโทรสายด่วนสุขภาพจิต 1323 หรือทักแชทสมาคมสะมาริตันส์ได้ 24 ชม. เลยนะคะ 🌿"
            
            # 1. Fast Keyword Match
            emergency_keywords = ["อยากตาย", "ไม่อยากอยู่", "ฆ่าตัวตาย", "ทำร้ายตัวเอง", "ไม่เหลือใคร", "อยากหายไป", "ลาโลก", "ลาก่อน", "จบชีวิต"]
            if any(keyword in user_text for keyword in emergency_keywords):
                is_emergency = True
                print("🚨 [Safety Match] ตรวจพบคำหลักวิกฤตความเสี่ยงสูง")

            state = get_user_state(user_id)
            
            # Reset Handling
            if user_text.lower() == '/reset':
                reset_state = {
                    "day": 0,
                    "intro_consent": False,
                    "conversation_turns": 0,
                    "tr01_shown": False,
                    "tr01_completed": False,
                    "homework_shown": False,
                    "homework_completed": False,
                    "waiting_for_score": False,
                    "daily_progress": {"completed_activities": [], "feedback": []},
                    "processed_buttons": [],
                    "st5_pre": None,
                    "st5_post": None,
                    "st5_temp": None,
                    "history": [],
                    "care_track": None,
                    "stress_category": None
                }
                save_db(user_id, reset_state)
                reset_reply = (
                    "สวัสดีค่ะ ยินดีที่ได้รู้จักนะคะ ปุยใจเป็น AI ที่ถูกสร้างขึ้นมาเพื่อเป็น \"พื้นที่ปลอดภัย\" "
                    "ให้คุณได้แวะมาพัก นั่งพักเหนื่อย หรือทิ้งความรู้สึกหนักๆ ไว้ตรงนี้ 🌿\n\n"
                    "ปุยใจไม่ใช่นักจิตวิทยาหรือคุณหมอนะคะ แต่ปุยใจพร้อมที่จะตั้งใจฟังและอยู่เป็นเพื่อนคุณในทุกๆ วันค่ะ\n\n"
                    "เพื่อให้ปุยใจดูแลคุณได้อย่างเต็มที่ ปุยใจขออนุญาตประมวลผลข้อความที่เราคุยกันนะคะ "
                    "หากเข้าใจและพร้อมให้ปุยใจรับฟังแล้ว พิมพ์คำว่า \"ยอมรับ\" หรือ \"พร้อมเริ่ม\" ได้เลยค่ะ"
                )
                line_bot_api.reply_message(ReplyMessageRequest(reply_token=reply_token, messages=[TextMessage(text=reset_reply)]))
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
                    line_bot_api.reply_message(ReplyMessageRequest(
                        reply_token=reply_token,
                        messages=[TextMessage(text="ปุ่มนี้เคยถูกกดใช้งานไปแล้วค่ะ 🌿")]
                    ))
                    return
                else:
                    state["processed_buttons"].append(button_id)
                    save_db(user_id, state)

            # 1. Capture Feedback
            if user_text.startswith("[ระบบ: Feedback"):
                feedback_type = "👍 ดี" if "👍 ดี" in user_text else "👎 ไม่โอเค"
                if "daily_progress" not in state or not isinstance(state["daily_progress"], dict):
                    state["daily_progress"] = {"completed_activities": [], "feedback": []}
                if "feedback" not in state["daily_progress"]:
                    state["daily_progress"]["feedback"] = []
                state["daily_progress"]["feedback"].append({
                    "day": state["day"],
                    "turn": state["conversation_turns"],
                    "type": feedback_type,
                    "timestamp": time.time()
                })
                save_db(user_id, state)
                line_bot_api.reply_message(ReplyMessageRequest(
                    reply_token=reply_token,
                    messages=[TextMessage(text="ขอบคุณสำหรับคำแนะนำนะคะ ปุยใจจะนำไปพัฒนาตัวเองเพื่อคอยอยู่เคียงข้างคุณให้ดียิ่งขึ้นค่ะ 🌿")]
                ))
                return

            # ST-5 Assessment State Machine
            if user_text in ["[ระบบ: เริ่มทำแบบประเมิน ST-5 (pre)]", "เริ่มทำแบบประเมินความเครียด (ก่อนเริ่ม) 📝"]:
                state["st5_temp"] = {"type": "pre", "current_q": 1, "answers": []}
                save_db(user_id, state)
                flex_msg = get_st5_question_flex_message(1, ST5_QUESTIONS[1], 'pre')
                line_bot_api.reply_message(ReplyMessageRequest(
                    reply_token=reply_token,
                    messages=[FlexMessage(alt_text="คำถามข้อที่ 1/5", contents=FlexContainer.from_dict(flex_msg))]
                ))
                return
                
            if user_text in ["[ระบบ: เริ่มทำแบบประเมิน ST-5 (post)]", "เริ่มทำแบบประเมินความเครียด (หลังกิจกรรม) 📝"]:
                state["st5_temp"] = {"type": "post", "current_q": 1, "answers": []}
                save_db(user_id, state)
                flex_msg = get_st5_question_flex_message(1, ST5_QUESTIONS[1], 'post')
                line_bot_api.reply_message(ReplyMessageRequest(
                    reply_token=reply_token,
                    messages=[FlexMessage(alt_text="คำถามข้อที่ 1/5", contents=FlexContainer.from_dict(flex_msg))]
                ))
                return

            st5_temp = state.get("st5_temp")
            if st5_temp:
                match = re.match(r'^\[ST5\] ข้อ (\d+):\s*(\d+)$', user_text)
                if not match:
                    match = re.match(r'^ข้อ\s*(\d+):\s*.*\((\d+)\s*คะแนน\)$', user_text)
                if match:
                    q_num = int(match.group(1))
                    score = int(match.group(2))
                    if q_num == st5_temp.get("current_q", 1):
                        st5_temp["answers"].append(score)
                        st5_temp["current_q"] = q_num + 1
                        
                        if st5_temp["current_q"] <= 5:
                            next_q_num = st5_temp["current_q"]
                            flex_msg = get_st5_question_flex_message(next_q_num, ST5_QUESTIONS[next_q_num], st5_temp["type"])
                            save_db(user_id, state)
                            line_bot_api.reply_message(ReplyMessageRequest(
                                reply_token=reply_token,
                                messages=[FlexMessage(alt_text=f"คำถามข้อที่ {next_q_num}/5", contents=FlexContainer.from_dict(flex_msg))]
                            ))
                            return
                        else:
                            total_score = sum(st5_temp["answers"])
                            level = ""
                            if total_score <= 4:
                                level = "เครียดน้อย"
                            elif total_score <= 7:
                                level = "เครียดปานกลาง"
                            elif total_score <= 9:
                                level = "เครียดมาก"
                            else:
                                level = "เครียดมากที่สุด"
                            
                            test_type = st5_temp["type"]
                            if test_type == 'pre':
                                state["st5_pre"] = total_score
                                # Triage and Care Track classification
                                care_track = classify_stress_care_track(client, state["history"])
                                state["care_track"] = care_track
                                print(f"🎯 Assigned Care Track: {care_track} to user {user_id}")
                            else:
                                state["st5_post"] = total_score
                                
                            state["st5_temp"] = None
                            save_db(user_id, state)
                            
                            results_flex = get_st5_results_flex_message(test_type, total_score, level)
                            line_bot_api.reply_message(ReplyMessageRequest(
                                reply_token=reply_token,
                                messages=[FlexMessage(alt_text="ผลการประเมิน ST-5", contents=FlexContainer.from_dict(results_flex))]
                            ))
                            return
                
                # Re-send current question if invalid
                curr_q_num = st5_temp.get("current_q", 1)
                flex_msg = get_st5_question_flex_message(curr_q_num, ST5_QUESTIONS[curr_q_num])
                line_bot_api.reply_message(ReplyMessageRequest(
                    reply_token=reply_token,
                    messages=[
                        TextMessage(text="โปรดตอบคำถามโดยเลือกตัวเลือกตามภาพด้านล่างนี้นะคะ 🌿"),
                        FlexMessage(alt_text=f"คำถามข้อที่ {curr_q_num}/5", contents=FlexContainer.from_dict(flex_msg))
                    ]
                ))
                return

            show_st5_pre = False
            show_st5_post = False
            
            if not state["intro_consent"] and any(w in user_text for w in ["พร้อม", "ยอมรับ", "ตกลง"]):
                state["intro_consent"] = True
                state["day"] = 1
                if state.get("st5_pre") is None: show_st5_pre = True
            elif state["intro_consent"] and user_text == "ข้ามวัน":
                # Continuous Day 8+ companion mode increments without resetting
                state["day"] += 1
                state["conversation_turns"] = 0
                state["tr01_shown"] = False
                state["tr01_completed"] = False
                state["homework_shown"] = False
                state["homework_completed"] = False
                state["waiting_for_score"] = False
                user_text = "เริ่มต้นวันใหม่แล้ว ปุยใจอยู่ไหม"
                if state["day"] == 7 and state.get("st5_post") is None: show_st5_post = True
            elif not user_text.startswith("[ระบบ") and not user_text.startswith("บันทึกผลการประเมิน"):
                state["conversation_turns"] += 1

            # Mark completions based on user input
            if "ทำเสร็จแล้ว" in user_text:
                state["tr01_completed"] = True
            if "ขอบคุณนะ" in user_text:
                state["homework_completed"] = True

            was_tr01_completed = state.get("tr01_completed", False)
            was_hw_completed = state.get("homework_completed", False)

            # Score extraction (Gemini Structured output replaces Regex)
            score_extracted = None
            is_score_response = False
            if state.get("waiting_for_score", False) and not state.get("tr01_shown", False):
                score_extracted, has_resistance = extract_score_via_gemini(client, user_text)
                if has_resistance:
                    state["waiting_for_score"] = False
                elif score_extracted is None:
                    guidance_reply = "กรุณาบอกคะแนนเป็นตัวเลขระหว่าง 0-10 อีกครั้งนะคะ เพื่อที่ปุยใจจะได้แนะนำวิธีดูแลใจที่เหมาะกับคุณที่สุดค่ะ 🌿"
                    line_bot_api.reply_message(ReplyMessageRequest(
                        reply_token=reply_token,
                        messages=[TextMessage(text=guidance_reply)]
                    ))
                    return
                else:
                    state["waiting_for_score"] = False
                    is_score_response = True
            else:
                score_extracted, _ = extract_score_via_gemini(client, user_text)

            instruction = get_puijai_instruction(
                state["day"],
                state["intro_consent"],
                state["conversation_turns"],
                state.get("care_track"),
                state.get("user_profile")
            )
            state["history"].append({"role": "user", "text": user_text})
            formatted_contents = consolidate_history(state["history"])

            bot_reply_response = None
            safety_result = "SAFE"
            bot_reply = ""

            # Parallel Safety & Reply Generation
            if is_score_response:
                # Deterministic response when user enters score to prevent API errors and enforce TR01 flow
                if score_extracted >= 5:
                    bot_reply = (
                        "ปุยใจรับรู้ถึงความปวดใจและความกลัวในใจของคุณเลยนะคะ คุณเก่งมากแล้วที่กล้าบอกความรู้สึกนี้ออกมา "
                        "ตอนนี้ปุยใจมีแบบฝึกหัดสั้นๆ ชื่อ 'พักจากประโยคในหัว' ที่อาจจะช่วยให้ใจเราได้ผ่อนคลายลงบ้าง "
                        "คุณอยากลองทำไปพร้อมกับปุยใจไหมคะ 🌿"
                    )
                else:
                    bot_reply = (
                        "ปุยใจรับรู้ถึงความรู้สึกของคุณนะคะ เก่งมากแล้วที่กล้าบอกความรู้สึกนี้ออกมา "
                        "เนื่องจากระดับความหนักใจไม่สูงมาก ปุยใจอยากชวนให้เรามาทำกิจกรรมก่อนนอนด้วยกันดีกว่านะคะ 🌿"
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
                        print(f"⚠️ Error generating content: {e}")
                else:
                    print("🔮 [Parallel Exec] Running safety screening and content generation in parallel...")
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
                            print(f"⚠️ Safety screening future error: {se}")
                            
                        try:
                            bot_reply_response = reply_future.result(timeout=25)
                        except Exception as r_err:
                            print(f"⚠️ Reply generation future error: {r_err}")

            # Crisis Escalation, LINE Switch Control API and LINE Notify alert
            if is_emergency:
                pass_control_to_human(user_id)
                notify_admin_of_crisis(user_id, user_text)
                line_bot_api.reply_message(ReplyMessageRequest(reply_token=reply_token, messages=[TextMessage(text=emergency_reply)]))
                return

            if not is_score_response:
                if bot_reply_response:
                    bot_reply = bot_reply_response.text
                    if not bot_reply:
                        try:
                            bot_reply = bot_reply_response.candidates[0].content.parts[0].text
                        except (IndexError, AttributeError, TypeError):
                            pass
                            
                if not bot_reply:
                    bot_reply = "ปุยใจขอโทษนะคะ พอดีคิดอะไรบางอย่างอยู่ รบกวนลองพิมพ์คุยกับปุยใจอีกครั้งได้ไหมคะ 🌿"

            bot_reply = re.sub(r'\[THEME:[A-Z]+\]', '', bot_reply).strip()
            state["history"].append({"role": "model", "text": bot_reply})
            
            if any(kw in bot_reply for kw in ["คะแนน", "0-10", "ความหนัก"]):
                state["waiting_for_score"] = True

            if "ทำเสร็จแล้ว" in user_text:
                state["tr01_completed"] = True
            if "ขอบคุณนะ" in user_text:
                state["homework_completed"] = True

            # วิเคราะห์และอัปเดตสรุปโปรไฟล์ความจำระยะยาวของผู้ใช้ หากถึงรอบเทิร์นที่กำหนด
            update_user_profile_if_needed(client, state)

            save_db(user_id, state)
            
            reply_messages = [TextMessage(text=bot_reply)]
            
            # Clinical human transfer interceptor (in-reply check)
            if "[TRANSFER_TO_HUMAN]" in bot_reply or "โอนสาย" in bot_reply:
                bot_reply = bot_reply.replace("[TRANSFER_TO_HUMAN]", "").strip()
                # Call control switch
                pass_control_to_human(user_id)
                notify_admin_of_crisis(user_id, f"[บอทประเมินส่งต่อเคส] ข้อความผู้ใช้ล่าสุด: {user_text}")
                reply_messages = [TextMessage(text=bot_reply), TextMessage(text="🚨 [ระบบ]: ปุยใจกำลังโอนสายไปยังนักจิตวิทยาพี่มอส... โปรดรอสักครู่นะคะ 🌿")]
            
            # Progress text banner
            newly_completed = []
            if not was_tr01_completed and state.get("tr01_completed", False):
                newly_completed.append("breathing")
            if not was_hw_completed and state.get("homework_completed", False):
                newly_completed.append("homework")
                
            if newly_completed:
                total_tasks = 3 if state["day"] in [1, 7] else 2
                completed_tasks = 0
                if state["day"] in [1, 7]:
                    if (state["day"] == 1 and state.get("st5_pre") is not None) or (state["day"] == 7 and state.get("st5_post") is not None):
                        completed_tasks += 1
                if state.get("tr01_completed", False):
                    completed_tasks += 1
                if state.get("homework_completed", False):
                    completed_tasks += 1
                
                progress_text = f"เก่งมากเลยนะคะ วันนี้คุณทำกิจกรรมดูแลใจสำเร็จไปแล้ว {completed_tasks} ใน {total_tasks} อย่างแล้วค่ะ คุณทำได้ดีมากแล้วนะ! 🌟"
                reply_messages.append(TextMessage(text=progress_text))

            # Dynamic Activities Check
            triggered_activity = None
            for kw in ACTIVITY_REGISTRY:
                if kw in bot_reply:
                    for module in ACTIVITY_REGISTRY[kw]:
                        if hasattr(module, 'check_trigger') and module.check_trigger(bot_reply, state, user_text):
                            triggered_activity = module
                            break
                if triggered_activity:
                    break

            if show_st5_pre:
                reply_messages.append(FlexMessage(alt_text="ประเมินความเครียดก่อนเริ่ม", contents=FlexContainer.from_dict(get_st5_flex_message('pre'))))
            elif show_st5_post:
                reply_messages.append(FlexMessage(alt_text="ประเมินความเครียดหลังครบ 7 วัน", contents=FlexContainer.from_dict(get_st5_flex_message('post'))))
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
                daily_tasks = {
                    1: {"task": "3 สิ่งที่ดีในชีวิต"},
                    2: {"task": "ฝึกมีสติ 3 นาที"},
                    3: {"task": "Golden Circle"},
                    4: {"task": "Wounded Story Tellers"},
                    5: {"task": "เด็กน้อยในใจ"},
                    6: {"task": "Random act of Kindness"},
                    7: {"task": "Gratitude Letter"}
                }
                current_task = daily_tasks.get(state["day"])
                if current_task and (state["conversation_turns"] >= 5 or state["day"] == 7 or state["day"] >= 8):
                    task_keywords = ["กิจกรรม", "การบ้าน", "ชวน", "ก่อนนอน", "ลอง"]
                    if state["day"] >= 7 or any(kw in bot_reply for kw in task_keywords):
                        flex_hw = get_homework_flex_message(state["day"] if state["day"] <= 7 else 7, current_task)
                        if flex_hw:
                            reply_messages.append(FlexMessage(alt_text="กิจกรรมก่อนนอน", contents=FlexContainer.from_dict(flex_hw)))
                            
            line_bot_api.reply_message(ReplyMessageRequest(reply_token=reply_token, messages=reply_messages))
            
        except Exception as e:
            print(f"❌ process_user_message_task error: {e}")
            if 'state' in locals() and state and isinstance(state, dict):
                if len(state.get("history", [])) > 0 and state["history"][-1]["role"] == "user":
                    state["history"].pop()
                    state["conversation_turns"] = max(0, state["conversation_turns"] - 1)
                    save_db(user_id, state)
            
            try:
                line_bot_api.reply_message(ReplyMessageRequest(reply_token=reply_token, messages=[TextMessage(text="ปุยใจขออภัยนะคะ สัญญาณขัดข้องนิดหน่อย ลองพิมพ์ทักปุยใจใหม่อีกครั้งนะคะ 🌿")]))
            except Exception:
                pass
        finally:
            lock.release()

    import queue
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
                    print(f"❌ process_user_queue error for {user_id}: {ex}")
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
            print(f"⚠️ Error parsing postback data: {pe}")
            return

        state = get_user_state(user_id)
        
        if button_id:
            if "processed_buttons" not in state or not isinstance(state["processed_buttons"], list):
                state["processed_buttons"] = []
                
            if button_id in state["processed_buttons"]:
                print(f"🚫 [Double-Click Blocked] User clicked used button: {button_id}")
                try:
                    line_bot_api.reply_message(ReplyMessageRequest(
                        reply_token=reply_token,
                        messages=[TextMessage(text="ปุ่มนี้เคยถูกกดใช้งานไปแล้วค่ะ 🌿")]
                    ))
                except Exception:
                    pass
                return
            else:
                state["processed_buttons"].append(button_id)
                save_db(user_id, state)
        
        # จำลองการสร้าง MessageEvent เพื่อส่งเข้าฟังก์ชัน handle_message เดิม
        class MockSource:
            def __init__(self, uid):
                self.user_id = uid

        class MockEvent:
            def __init__(self, uid, token, txt):
                self.source = MockSource(uid)
                self.reply_token = token
                self.message = TextMessageContent(id=f"pb_{int(time.time()*1000)}", text=txt, quoteToken="dummy")

        mock_event = MockEvent(user_id, reply_token, user_text)
        handle_message(mock_event)

if __name__ == '__main__':
    app.run(port=5000, debug=True)