import json
import logging
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Lock

# pyrefly: ignore [missing-import]
from aiohttp import client_exceptions
# pyrefly: ignore [missing-import]
from google import genai
# pyrefly: ignore [missing-import]
from google.genai import types
# pyrefly: ignore [missing-import]
from pydantic import BaseModel, Field

try:
    from config import GEMINI_MODEL
except ImportError:
    GEMINI_MODEL = os.getenv('GEMINI_MODEL', 'gemini-2.5-flash')

from config import CACHE_FILE, GEMINI_API_KEY, METRICS_FILE
from database import USE_FIREBASE, db

logger = logging.getLogger(__name__)

# Lazy initialization for GenAI Client to prevent blocking during module import
_client_instance = None

def get_gemini_client():
    global _client_instance
    if _client_instance is not None:
        return _client_instance
    if not GEMINI_API_KEY:
        return None
    try:
        _client_instance = genai.Client(api_key=GEMINI_API_KEY)
    except Exception as e:
        logger.warning("Failed to initialize genai.Client: %s", e)
        _client_instance = None
    return _client_instance

def __getattr__(name: str):
    if name == "client":
        return get_gemini_client()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

# Supported Gemini models with automatic fallback
_fallback_candidates = [GEMINI_MODEL, "gemini-2.5-flash", "gemini-2.0-flash", "gemini-2.0-flash-lite"]
DEFAULT_GEMINI_MODELS = list(dict.fromkeys([m for m in _fallback_candidates if m]))

# Cache & Metrics
RESPONSE_CACHE = {}
metrics_file_lock = Lock()
cache_file_lock = Lock()
bg_executor = ThreadPoolExecutor(max_workers=5)

# Circuit breaker: track consecutive failures per model
_model_fail_counts = {}
_MODEL_FAIL_THRESHOLD = 3


def load_metrics():
    if USE_FIREBASE and db:
        try:
            # pyrefly: ignore [missing-attribute]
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

def save_metrics(metrics):
    def _save():
        with metrics_file_lock:
            if USE_FIREBASE and db:
                try:
                    # pyrefly: ignore [missing-attribute]
                    db.collection('metrics').document('summary').set(metrics)
                except Exception:
                    pass
            try:
                with open(METRICS_FILE, 'w', encoding='utf-8') as f:
                    json.dump(metrics, f, ensure_ascii=False, indent=4)
            except Exception:
                pass
    bg_executor.submit(_save)

def load_cache():
    if USE_FIREBASE and db:
        try:
            # pyrefly: ignore [missing-attribute]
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

MAX_CACHE_ENTRIES = 1000

def save_cache(cache_data):
    """Save response cache asynchronously with capacity pruning to prevent memory leak."""
    if isinstance(cache_data, dict) and len(cache_data) > MAX_CACHE_ENTRIES:
        # Keep latest MAX_CACHE_ENTRIES items
        pruned_keys = list(cache_data.keys())[:-MAX_CACHE_ENTRIES]
        for k in pruned_keys:
            cache_data.pop(k, None)

    def _save():
        with cache_file_lock:
            if USE_FIREBASE and db:
                try:
                    # pyrefly: ignore [missing-attribute]
                    db.collection('metrics').document('cache').set(cache_data)
                except Exception:
                    pass
            try:
                with open(CACHE_FILE, 'w', encoding='utf-8') as f:
                    json.dump(cache_data, f, ensure_ascii=False, indent=4)
            except Exception:
                pass
    bg_executor.submit(_save)

# Initialize Cache
try:
    RESPONSE_CACHE.update(load_cache())
except Exception:
    pass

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
    match = re.search(r'(?:^|[^\d])(10|[0-9])(?:[^\d]|$)', text)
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

def generate_smart_local_reply(contents, instruction=""):
    """สร้างคำตอบจำลองอัจฉริยะ (Local Dynamic AI Response) เมื่อ Gemini API ไม่พร้อมใช้งาน"""
    import random
    user_text = ""
    if isinstance(contents, list) and contents:
        last_item = contents[-1]
        if isinstance(last_item, dict):
            parts = last_item.get("parts", [])
            if parts and isinstance(parts, list):
                first_part = parts[0]
                if isinstance(first_part, dict):
                    user_text = first_part.get("text", "")
                elif isinstance(first_part, str):
                    user_text = first_part
            elif "text" in last_item:
                user_text = last_item.get("text", "")
    elif isinstance(contents, str):
        user_text = contents

    text_lower = user_text.lower().strip()
    
    name_clause = ""
    if "👤 ชื่อผู้ฟัง:" in instruction:
        try:
            name_part = instruction.split("👤 ชื่อผู้ฟัง:")[1].split("]")[0].strip()
            if name_part and name_part != "ผู้ใช้งาน":
                name_clause = f"คุณ{name_part}"
        except Exception:
            pass

    np = f" {name_clause}" if name_clause else ""

    if any(k in text_lower for k in ["เครียด", "กดดัน", "งานเยอะ", "เรียนหนัก", "สอบ"]):
        options = [
            f"ช่วงนี้ภาระและความคาดหวังคงโถมเข้ามาพร้อมกันใช่ไหมคะ{np} 💛---การรู้สึกตึงและอึดอัดเป็นเรื่องธรรมชาติมากๆ เมื่อเราต้องแบกรับอะไรหลายอย่าง---ลองค่อยๆ หายใจเข้าลึกๆ ปล่อยให้ตัวเองได้พักสักก้าวน้า ปุยใจคอยอยู่เป็นพื้นที่ปลอดภัยให้คุณเสมอค่ะ 🌿",
            f"สัมผัสได้ถึงความตึงและความกดดันในใจเลยค่ะ{np} 🌿---ไม่แปลกเลยที่คุณจะรู้สึกหนักหน่วงขนาดนี้---ไม่ต้องรีบเร่งตัวเองนะ ปุยใจพร้อมโอบอุ้มและอยู่เคียงข้างคุณเสมอค่ะ ✨"
        ]
        return random.choice(options)
    elif any(k in text_lower for k in ["เหนื่อย", "ท้อ", "ไม่ไหว", "เหนื่อยมาก", "หมดแรง"]):
        options = [
            f"การทุ่มเทลุยมาอย่างต่อเนื่อง ย่อมทำให้พลังกายและใจล้าได้เป็นเรื่องธรรมดาเลยน้า{np} 💛---วันนี้ทิ้งตัวลงพักผ่อนได้เต็มที่ ไม่ต้องฝืนหรือกดดันตัวเองเลยนะ---ปุยใจส่งอ้อมกอดนุ่มๆ มาโอบอุ้มความล้าของคุณตรงนี้เสมอค่ะ ✨",
            f"ส่งอ้อมกอดและกำลังใจมาให้อย่างที่สุดเลยน้า{np} 🌿---คุณทำเต็มที่และเก่งมากๆ แล้วในจุดที่ยืนอยู่---เหนื่อยก็พักผ่อนให้สบายใจนะ ปุยใจพร้อมเคียงข้างคุณเสมอค่ะ 💛"
        ]
        return random.choice(options)
    elif any(k in text_lower for k in ["เศร้า", "ร้องไห้", "เสียใจ", "ดิ่ง"]):
        options = [
            f"ความรู้สึกจุกและดิ่งในใจตอนนี้ มันสมเหตุสมผลมากๆ เลยนะ{np} 💛---อนุญาตให้ความเสียใจได้ไหลออกมาได้เลย ไม่ต้องเกรงใจใครนะ---ปุยใจจะคอยอยู่เคียงข้าง และประคองหัวใจคุณตรงนี้ไม่ไปไหนแน่นอนค่ะ ✨",
            f"โอบกอดใจไว้นะคะ{np} 🌿---ไม่ว่าจะรู้สึกหนักหน่วงแค่ไหน ไม่ต้องเก็บไว้คนเดียวเด็ดขาดน้า---ปุยใจพร้อมอยู่เป็นพื้นที่ปลอดภัยและรับฟังคุณเสมอค่ะ 💛"
        ]
        return random.choice(options)
    elif any(k in text_lower for k in ["สวัสดี", "หวัดดี", "มอนิ่ง", "ทัก", "ปุยใจ"]):
        options = [
            f"สวัสดีค่า{np} ✨ ดีใจจังเลยที่ได้คุยกัน วันนี้เจอเรื่องอะไรมา เล่าให้ปุยใจฟังได้เลยน้า 💛",
            f"ทักทายยามนี้ค่า{np} 🌿 ยินดีต้อนรับเสมอนะคะ วันนี้มีเรื่องราวอะไรในใจ อยากบอกเล่าให้ปุยใจฟังไหมเอ่ย ✨",
            f"สวัสดีค่ะ{np} 💛 วันนี้ใจเป็นอย่างไรบ้างเอ่ย ปุยใจพร้อมรับฟังและคุยด้วยเสมอเลยนะคะ ✨"
        ]
        return random.choice(options)
    elif any(k in text_lower for k in ["ฝันดี", "นอนแล้ว", "ไปนอน"]):
        options = [
            f"คืนนี้ฝันดีนะ{np} 🌙✨ พักผ่อนให้เต็มที่น้า ทิ้งเรื่องเหนื่อยๆ ของวันนี้ไว้ก่อน ปุยใจคอยส่งกำลังใจให้เสมอค่ะ 💛",
            f"พักผ่อนให้สบายใจน้า{np} 🌙 หลับฝันดีและตื่นมาพร้อมความอบอุ่นใจน้า ปุยใจอยู่ตรงนี้เสมอค่ะ ✨",
            f"ราตรีสวัสดิ์ค่า{np} 🌙✨ พักกายพักใจให้สบายเลยน้า 💛"
        ]
        return random.choice(options)
    elif any(k in text_lower for k in ["ขอบคุณ", "ขอบใจ"]):
        options = [
            f"ยินดีมากๆ เลยค่ะ{np} 💛 แค่ได้เป็นกำลังใจเล็กๆ ในเรื่องนี้ ปุยใจก็ดีใจที่สุดแล้วค่ะ ✨",
            f"ด้วยความยินดีเสมอเลยค่ะ{np} 🌿 มีเรื่องอะไรแวะมาคุยหรือระบายกับปุยใจได้ตลอดเลยน้า ✨",
            f"ยินดีที่สุดเลยค่ะ{np} 💛 ปุยใจภูมิใจในตัวคุณมากๆ นะคะ ✨"
        ]
        return random.choice(options)
    else:
        options = [
            f"ปุยใจตั้งใจฟังและอยู่เคียงข้างคุณเสมอนะคะ{np} 💛 สัมผัสได้ถึงความรู้สึกในใจที่คุณถ่ายทอดมาเลยนะ ลองพิมพ์เล่าเพิ่มเติมได้ตลอดเลย ปุยใจพร้อมรับฟังค่ะ ✨",
            f"ปุยใจรับรู้และพร้อมอยู่ข้างๆ คุณเสมอนะคะ{np} 🌿 มีรายละเอียดตรงไหนอยากระบายเพิ่ม บอกเล่าส่งมาได้สบายๆ เลยน้า 💛",
            f"ปุยใจพร้อมอยู่เป็นเพื่อนรับฟังคุณเสมอเลยค่ะ{np} 💛 บอกเล่าสิ่งที่อยู่ในใจเพิ่มเติมมาได้เสมอเลยนะคะ ✨"
        ]
        return random.choice(options)

class FallbackResponse:
    def __init__(self, text):
        self.text = text

def generate_content_with_fallback(client, contents, instruction="", temperature=0.85, use_cache=False):
    """เรียกใช้ Gemini API โดยมีระบบ Fallback, Retry, Dynamic Sampling, Circuit Breaker และ Metrics Logging"""
    client = client or get_gemini_client()
    cache_key = None
    if use_cache:
        try:
            cache_key = json.dumps({"instruction": instruction, "contents": contents}, sort_keys=True)
        except Exception:
            cache_key = None

    if cache_key and cache_key in RESPONSE_CACHE:
        print("🚀 [CACHE HIT] Using cached response")
        class CachedResponse:
            def __init__(self, text):
                self.text = text
        return CachedResponse(RESPONSE_CACHE[cache_key])

    # Convert dict-based contents to types.Content for google-genai SDK compatibility
    sdk_contents = []
    normalized_list = []
    if isinstance(contents, list):
        for msg in contents:
            if isinstance(msg, dict):
                r = str(msg.get("role") or "user").strip().lower()
                role = "model" if r in ("model", "assistant", "bot") else "user"
                txt = ""
                if "text" in msg and msg["text"]:
                    txt = str(msg["text"]).strip()
                elif "content" in msg and msg["content"]:
                    txt = str(msg["content"]).strip()
                elif "parts" in msg and msg["parts"]:
                    pts = []
                    for p in msg["parts"]:
                        if isinstance(p, dict) and "text" in p and p["text"]:
                            pts.append(str(p["text"]).strip())
                        elif isinstance(p, str) and p.strip():
                            pts.append(p.strip())
                    txt = "\n".join(pts)
                if txt:
                    normalized_list.append({"role": role, "text": txt})
            elif isinstance(msg, str) and msg.strip():
                normalized_list.append({"role": "user", "text": msg.strip()})
    elif isinstance(contents, str) and contents.strip():
        normalized_list.append({"role": "user", "text": contents.strip()})

    # Merge consecutive messages with the same role (Gemini API requirement)
    merged = []
    for item in normalized_list:
        if merged and merged[-1]["role"] == item["role"]:
            merged[-1]["text"] += "\n" + item["text"]
        else:
            merged.append(item)

    # Ensure conversation starts with 'user' turn
    while merged and merged[0]["role"] != "user":
        merged.pop(0)

    for item in merged:
        sdk_contents.append(types.Content(role=item["role"], parts=[types.Part.from_text(text=item["text"])]))

    if not sdk_contents:
        sdk_contents.append(types.Content(role="user", parts=[types.Part.from_text(text="สวัสดี")]))

    if not client:
        print("⚠️ Gemini Client is not initialized (missing or invalid API key). Returning warm smart local response.")
        return FallbackResponse(generate_smart_local_reply(contents, instruction))

    models_to_try = DEFAULT_GEMINI_MODELS
    
    last_exception = None
    for model in models_to_try:
        # Circuit breaker: skip model if it failed too many times consecutively
        if _model_fail_counts.get(model, 0) >= _MODEL_FAIL_THRESHOLD:
            print(f"⚡ [Circuit Breaker] ข้ามโมเดล {model} (failed {_model_fail_counts[model]} ครั้งติดต่อกัน)")
            continue

        for attempt in range(3):
            try:
                print(f"🔮 กำลังเรียกใช้โมเดล: {model} (Attempt {attempt+1})...")
                t0 = time.time()
                
                # Build Generation Config with repetition penalties if available
                config_kwargs = {
                    "system_instruction": instruction,
                    "temperature": temperature,
                }
                try:
                    config_obj = genai.types.GenerateContentConfig(
                        system_instruction=instruction,
                        temperature=temperature,
                        presence_penalty=0.5,
                        frequency_penalty=0.5
                    )
                except Exception:
                    config_obj = genai.types.GenerateContentConfig(**config_kwargs)

                response = client.models.generate_content(
                    model=model,
                    contents=sdk_contents,
                    config=config_obj
                )
                latency = time.time() - t0

                # Timeout protection: if response took > 15s, log warning but still use it
                if latency > 15:
                    print(f"⏱️ [Latency Warning] โมเดล {model} ใช้เวลา {latency:.2f}s (>15s threshold)")

                print(f"✅ สำเร็จด้วยโมเดล: {model} in {latency:.2f}s")
                
                # Reset circuit breaker on success
                _model_fail_counts[model] = 0
                
                # Record metrics
                try:
                    metrics = load_metrics()
                    # pyrefly: ignore [unsupported-operation]
                    metrics["total_conversations"] = metrics.get("total_conversations", 0) + 1
                    latencies = metrics.get("latencies", [])
                    # pyrefly: ignore [missing-attribute]
                    latencies.append(latency)
                    # pyrefly: ignore [bad-index]
                    metrics["latencies"] = latencies[-100:]
                    
                    today = time.strftime("%Y-%m-%d")
                    conv_by_day = metrics.get("conversations_by_day", {})
                    # pyrefly: ignore [missing-attribute, unsupported-operation]
                    conv_by_day[today] = conv_by_day.get(today, 0) + 1
                    metrics["conversations_by_day"] = conv_by_day

                    # Track timeout events
                    if latency > 15:
                        # pyrefly: ignore [unsupported-operation]
                        metrics["timeout_events"] = metrics.get("timeout_events", 0) + 1

                    save_metrics(metrics)
                except Exception as me:
                    print(f"⚠️ Failed to update metrics: {me}")
                
                # Cache response only if explicit caching requested
                if use_cache and cache_key:
                    RESPONSE_CACHE[cache_key] = response.text
                    try:
                        save_cache(RESPONSE_CACHE)
                    except Exception:
                        pass
                return response
            except Exception as e:
                last_exception = e
                _model_fail_counts[model] = _model_fail_counts.get(model, 0) + 1
                err_str = str(e)
                if "429" in err_str or "RESOURCE_EXHAUSTED" in err_str:
                    print(f"⏳ [Quota Limit] โมเดล {model} ถึงขีดจำกัดโควตาฟรีประจำวัน/นาที สลับโมเดล fallback ทันที...")
                else:
                    print(f"⚠️ โมเดล {model} ขัดข้อง (Attempt {attempt+1}, fails: {_model_fail_counts[model]}): {err_str[:120]}")
                
                # Record error in metrics
                try:
                    metrics = load_metrics()
                    # pyrefly: ignore [unsupported-operation]
                    metrics["errors"] = metrics.get("errors", 0) + 1
                    save_metrics(metrics)
                except Exception:
                    pass

                # Circuit breaker: skip to next model immediately if threshold reached
                if _model_fail_counts.get(model, 0) >= _MODEL_FAIL_THRESHOLD:
                    print(f"⚡ [Circuit Breaker Triggered] โมเดล {model} ถูกข้ามชั่วคราว")
                    break

                # If quota/rate limit error, jump to next fallback model immediately without blocking
                if "429" in err_str or "RESOURCE_EXHAUSTED" in err_str or "quota" in err_str.lower():
                    break
                else:
                    break
            
    _model_fail_counts.clear()
    if last_exception:
        print(f"⏳ [Graceful Fallback] All Gemini model attempts failed ({last_exception}). Returning warm smart local reply.")
        return FallbackResponse(generate_smart_local_reply(contents, instruction))

    return FallbackResponse(generate_smart_local_reply(contents, instruction))

class ScoreExtraction(BaseModel):
    # pyrefly: ignore [bad-assignment]
    score: int = Field(default=None, description="The stress score extracted from the text, must be between 0 and 10. If no score is mentioned, return null.")
    has_resistance: bool = Field(default=False, description="True if the user refuses to give a score or says they don't want to answer.")

def extract_score_via_gemini(client, text):
    client = client or get_gemini_client()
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
    for model in DEFAULT_GEMINI_MODELS:
        try:
            response = client.models.generate_content(
                model=model,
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
            err_msg = str(e)
            if "429" in err_msg or "RESOURCE_EXHAUSTED" in err_msg:
                print(f"⏳ [Quota Notice] Model {model} reached API free tier limit. Switching to local rule fallback.")
            else:
                print(f"⚠️ Gemini score extraction notice ({model}): {err_msg[:120]}")

    score = extract_score_from_thai(text)
    resistance_keywords = ["ไม่อยาก", "ไม่รู้", "ไม่ทำ", "ปฏิเสธ", "ข้าม", "ไม่บอก"]
    has_resistance = any(kw in text.lower() for kw in resistance_keywords)
    return score, has_resistance

def classify_stress_care_track(client, history):
    client = client or get_gemini_client()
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
    
    for model in DEFAULT_GEMINI_MODELS:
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
            err_msg = str(e)
            if "429" in err_msg or "RESOURCE_EXHAUSTED" in err_msg:
                print(f"⏳ [Quota Notice] Model {model} reached API limit for care track classification.")
            else:
                print(f"⚠️ Notice classifying care track ({model}): {err_msg[:120]}")
    return "ความเครียดทั่วไป"

def update_user_profile_if_needed(client, state):
    """วิเคราะห์บทสนทนาและสร้างสรุปความทรงจำผู้ใช้ มิติอารมณ์ และความต้องการทางจิตใจ (High-EQ Context & Emotional Memory)"""
    client = client or get_gemini_client()
    if not client:
        return
    history = state.get("history", [])
    if len(history) < 2:
        return
        
    turns = state.get("conversation_turns", 0)
    # Run memory update every 2 turns or if memory is still empty
    if turns > 0 and turns % 2 != 0 and state.get("user_profile"):
        return
        
    if not client:
        # Fallback local memory summary if Gemini client is offline
        recent_user_msgs = [m.get("text", "") for m in history if isinstance(m, dict) and m.get("role") == "user" and m.get("text")]
        if recent_user_msgs:
            last_msg = recent_user_msgs[-1].strip()
            if len(last_msg) > 5 and not state.get("user_profile"):
                state["user_profile"] = f"ผู้ฟังเล่าเรื่องราวความรู้สึกว่า: '{last_msg[:80]}'"
        return

    logger.info("🧠 [Memory Agent] Extracting High-EQ Emotional Memory & User Context...")

    MAX_PROFILE_HISTORY_MESSAGES = 25
    MAX_MESSAGE_CHARS = 800
    recent_history = history[-MAX_PROFILE_HISTORY_MESSAGES:]

    chat_str = ""
    for msg in recent_history:
        role = "ผู้ใช้" if msg.get("role") == "user" else "ปุยใจ"
        text = msg.get("text", "") or ""
        if len(text) > MAX_MESSAGE_CHARS:
            text = text[:MAX_MESSAGE_CHARS] + "..."
        chat_str += f"{role}: {text}\n"
        
    instruction = (
        "You are an expert high-EQ psychological memory agent for a counseling chatbot named Puijai. "
        "Your task is to extract a rich, high-EQ emotional memory profile of the user from the conversation history. "
        "\nTarget Structure (Write 2-4 clear, warm sentences in Thai):\n"
        "- 📖 เรื่องราวและเหตุการณ์หลัก: (สิ่งที่เกิดขึ้น เช่น ปัญหาการเรียน, งาน, ความสัมพันธ์, เหตุการณ์กระทบใจ)\n"
        "- 💖 มิติอารมณ์และความรู้สึกที่ซ่อนอยู่: (ความล้าลึกๆ, ความกลัวล้มเหลว, ความนอยด์, ความรู้สึกทุ่มเทแต่ไม่มีใครเห็นค่า)\n"
        "- 🌿 ความต้องการทางจิตใจ: (ต้องการการรับฟังอย่างไม่ตัดสิน, ต้องการพักผ่อน, หรือต้องการอ้อมกอดทางใจ)\n"
        "\nRules:\n"
        "1. Seamlessly merge current memory with new details.\n"
        "2. Avoid dry clinical terms — use warm, empathetic Thai narrative.\n"
        "3. Focus on capturing emotional nuance so Puijai can respond with high-EQ empathy."
    )
    
    current_profile = state.get("user_profile", "")
    content_prompt = f"Current profile memory: {current_profile}\n\nRecent conversation history:\n{chat_str}"
    
    for model in DEFAULT_GEMINI_MODELS:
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
                logger.info("🧠 Memory profile updated successfully.")
                print(f"🧠 [Memory Agent Success] สรุปประวัติและเนื้อเรื่องสำเร็จ: {summary}")
                break
        except Exception as e:
            logger.warning("Memory update error with model %s: %s", model, e)
            print(f"⚠️ Memory Agent error with model {model}: {e}")

    # Extract Clinical Metrics
    clinical_instruction = (
        "You are a clinical psychologist extraction assistant. Analyze the user's conversation with PuiJai.\n"
        "Extract exactly 3 values in JSON format:\n"
        "1. 'primary_stressor': Choose one from ['การเรียน', 'การทำงาน', 'เพื่อน/ความสัมพันธ์', 'ครอบครัว', 'สุขภาพ', 'เป้าหมายชีวิต', 'อื่นๆ'] followed by a brief reason in parentheses (e.g. 'การเรียน (เรียนไม่ไหว)')\n"
        "2. 'state_feeling': Choose one from ['Burnout', 'เหนื่อยล้า', 'ท้อแท้', 'สับสน', 'ซึมเศร้า/เครียดจัด', 'วิตกกังวล', 'ปกติ/ดีขึ้น'] followed by details in parentheses (e.g. 'Burnout (หมดไฟเรียน)')\n"
        "3. 'coping_strategy': Recommend a customized gentle coping strategy for them in 2-4 words in Thai (e.g. 'ใจดีกับตัวเอง', 'พักผ่อนเต็มที่', 'คุยระบายเพิ่ม', 'ฝึกหายใจคลายเครียด')\n\n"
        "Return ONLY a raw valid JSON object with the keys 'primary_stressor', 'state_feeling', and 'coping_strategy'. Do not use markdown wrappers."
    )
    for model in DEFAULT_GEMINI_MODELS:
        try:
            chat_str = None
            response = client.models.generate_content(
                model=model,
                contents=chat_str,
                config=genai.types.GenerateContentConfig(
                    system_instruction=clinical_instruction,
                    temperature=0.0
                )
            )
            res_text = response.text.strip()
            if res_text.startswith("```"):
                res_text = re.sub(r"^```(json)?", "", res_text)
                res_text = re.sub(r"```$", "", res_text).strip()
            data = json.loads(res_text)
            # pyrefly: ignore [unknown-name]
            state["primary_stressor"] = data.get("primary_stressor", "ไม่ระบุ")
            # pyrefly: ignore [unknown-name]
            state["state_feeling"] = data.get("state_feeling", "ไม่ระบุ")
            # pyrefly: ignore [unknown-name]
            state["coping_strategy"] = data.get("coping_strategy", "ไม่ระบุ")
            # pyrefly: ignore [unknown-name]
            print(f"🏥 [Clinical Agent Success] Stressor: {state['primary_stressor']}, Feeling: {state['state_feeling']}, Coping: {state['coping_strategy']}")
            break
        except Exception as e:
            print(f"⚠️ Clinical metrics extraction failed with model {model}: {e}")

SAFETY_CACHE = {}

def should_skip_safety_screening(text, image_bytes=None, audio_bytes=None):
    if image_bytes or audio_bytes:
        return False
    if not text:
        return True
        
    text_clean = text.strip().lower()
    if len(text_clean) <= 4:
        worry_short_words = ["ตาย", "แย่", "ท้อ", "ล้า", "เจ็บ", "เศร้า", "กลัว", "ลา", "เลว", "พัง", "จม", "ทิ้ง"]
        if not any(w in text_clean for w in worry_short_words):
            return True
            
    if text_clean.startswith("ข้อ") and ("คะแนน" in text_clean or "แต้ม" in text_clean):
        return True
        
    system_skip_phrases = [
        "ตกลง", "ยอมรับ", "พร้อมเริ่ม", "ขอบคุณนะ", "ทำเสร็จแล้ว", 
        "เริ่มทำแบบประเมิน", "บันทึกผลการประเมิน", "เริ่มต้นวันใหม่แล้ว",
        "ปุยใจอยู่ไหม", "/reset"
    ]
    for phrase in system_skip_phrases:
        if phrase in text_clean:
            return True
            
    mental_health_triggers = [
        "เครียด", "เหนื่อย", "เศร้า", "ท้อ", "แย่", "เจ็บ", "ร้องไห้", "เบื่อ", "กลัว", 
        "กังวล", "อึดอัด", "นอนไม่หลับ", "เหงา", "ไม่มีใคร", "ตาย", "ไม่อยาก", "ลา", 
        "ไม่ไหว", "พัง", "เจ็บปวด", "หนักใจ", "กังวลใจ", "สิ้นหวัง", "หมดพลัง", "ทรมาน"
    ]
    if not any(trigger in text_clean for trigger in mental_health_triggers):
        return True
        
    return False

def check_user_safety(client, text="", image_bytes=None, image_mime=None, audio_bytes=None, audio_mime=None):
    client = client or get_gemini_client()
    if not client:
        return "SAFE"
        
    if text and not image_bytes and not audio_bytes:
        if text in SAFETY_CACHE:
            print("🚀 [SAFETY CACHE HIT] Using cached safety response")
            return SAFETY_CACHE[text]
            
    contents = []
    if text and text.strip():
        contents.append(f"User text: {text}")
        
    if image_bytes and image_mime:
        try:
            image_part = types.Part.from_bytes(data=image_bytes, mime_type=image_mime)
            # pyrefly: ignore [bad-argument-type]
            contents.append(image_part)
            contents.append("Check the image text and visuals for suicide, self-harm, or severe depression hints.")
        except Exception as e:
            print(f"⚠️ Error creating image part for safety check: {e}")
            
    if audio_bytes and audio_mime:
        try:
            audio_part = types.Part.from_bytes(data=audio_bytes, mime_type=audio_mime)
            # pyrefly: ignore [bad-argument-type]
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
    
    sdk_parts = []
    for p in contents:
        if isinstance(p, str):
            sdk_parts.append(types.Part.from_text(text=p))
        else:
            sdk_parts.append(p)
    sdk_contents = [types.Content(role="user", parts=sdk_parts)]

    for model in DEFAULT_GEMINI_MODELS:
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
            
    # Safety Net Fallback: Check local critical keywords if AI call fails
    crisis_keywords = [
        "ทำร้ายตัวเอง", "อยากตาย", "ฆ่าตัวตาย", "ลาโลก", "จบชีวิต", "ไม่อยากอยู่แล้ว", 
        "อยากหลับไม่ตื่น", "ท้อแท้จนไม่อยากอยู่",
        "ไม่มีทางออก", "หมดหวัง", "ไร้ค่า", "เป็นภาระ", "ไม่มีใครสนใจ", "อยากหายไป",
        "ไม่อยากตื่น", "อยากหลับไปยาวๆ", "ไม่มีค่า", "โลกไม่ต้องการ"
    ]
    if text and any(kw in text for kw in crisis_keywords):
        print("🚨 [Safety Net Fallback] Critical keyword matched after AI model failure")
        return "RISK"
        
    return "SAFE"

def extract_multimodal_content(client, image_bytes=None, image_mime=None, audio_bytes=None, audio_mime=None, video_bytes=None, video_mime=None):
    client = client or get_gemini_client()
    if not client:
        return ""
        
    contents = []
    instruction = ""
    
    if image_bytes and image_mime:
        try:
            image_part = types.Part.from_bytes(data=image_bytes, mime_type=image_mime)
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
            audio_part = types.Part.from_bytes(data=audio_bytes, mime_type=audio_mime)
            contents.append(audio_part)
            instruction = (
                "You are a speech-to-text transcriber. Listen to the audio and transcribe all spoken words in Thai. "
                "Reply ONLY with the transcription. Do not add explanations or notes."
            )
        except Exception:
            return "[ส่งข้อความเสียงแต่ระบบแปลงเนื้อหาไม่ได้]"
            
    elif video_bytes and video_mime:
        try:
            video_part = types.Part.from_bytes(data=video_bytes, mime_type=video_mime)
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
        
    sdk_parts = []
    for p in contents:
        if isinstance(p, str):
            sdk_parts.append(types.Part.from_text(text=p))
        else:
            sdk_parts.append(p)
    sdk_contents = [types.Content(role="user", parts=sdk_parts)]
    
    for model in DEFAULT_GEMINI_MODELS:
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

class PracticeSelection(BaseModel):
    # pyrefly: ignore [bad-assignment]
    emotional_axis: str = Field(description="Must be one of: 'aversion', 'craving_disappointment', 'confusion'")
    # pyrefly: ignore [bad-assignment]
    practice_base: str = Field(description="Must be one of: 'body', 'thought', 'heart'")
    # pyrefly: ignore [bad-assignment]
    reason: str = Field(description="Brief reason in Thai or English for selecting this emotional axis and practice base.")

def classify_practice_selection(client, history, user_text=""):
    """
    Classifies the user's emotional axis and practice base based on conversation history and text.
    Uses Gemini API with structured output and falls back to robust rule-based logic in case of errors.
    """
    # 1. Prepare conversation history text
    user_messages = []
    if history:
        for msg in history:
            if isinstance(msg, dict) and msg.get("role") == "user":
                user_messages.append(msg.get("text", ""))
            elif hasattr(msg, "role") and msg.role == "user":
                user_messages.append(getattr(msg, "text", ""))
    
    if user_text:
        user_messages.append(user_text)
        
    combined_user_text = " ".join([t for t in user_messages if t]).strip()
    
    # Simple word/char length check for "จำนวนคำ" constraint
    thai_char_length = len(combined_user_text.replace(" ", ""))
    
    # 2. Setup rule-based fallbacks
    def get_fallback_classification():
        # Classify emotional axis
        axis = "confusion"
        if thai_char_length < 15:
            # Low word count / short explanation defaults to confusion
            axis = "confusion"
        else:
            aversion_kws = ["โกรธ", "หงุดหงิด", "ทำไมต้อง", "รับไม่ได้", "ไม่อยากรู้สึก", "ไม่ควร", "ต่อต้าน", "เกลียด", "โมโห", "กรามแน่น", "ไหล่แข็ง", "มือเกร็ง"]
            disappointment_kws = ["เสียใจ", "ผิดหวัง", "เฟล", "เสียดาย", "แย่ใจ", "ใจตก", "โหวง", "เศร้า", "เสียน้ำตา", "เจ็บอก", "เบื่อ", "เซ็ง"]
            
            has_aversion = any(kw in combined_user_text for kw in aversion_kws)
            has_disappointment = any(kw in combined_user_text for kw in disappointment_kws)
            
            if has_aversion:
                axis = "aversion"
            elif has_disappointment:
                axis = "craving_disappointment"
            else:
                axis = "confusion"
                
        # Classify practice base
        base = "thought"
        body_kws = ["อก", "แน่น", "ตึง", "เกร็ง", "กราม", "ไหล่", "มือ", "กาย", "ตัว", "หัว", "ตื้อ", "หน้าอก", "ท้อง", "คอ", "เบลอ", "ชา"]
        thought_kws = ["คิด", "หัว", "สมอง", "ทำไม", "ประโยค", "คำถาม", "คิดวน", "วนเวียน", "หยุดคิดไม่ได้"]
        heart_kws = ["ใจ", "เจ็บ", "เศร้า", "ท้อ", "ผิดหวัง", "น้อยใจ", "เฟล", "ดุตัวเอง", "โทษตัวเอง", "ซ้ำเติม", "ไม่ดีพอ", "อ่อนโยน", "ปลอบ"]
        
        # Count keyword hits to determine base
        body_hits = sum(1 for kw in body_kws if kw in combined_user_text)
        thought_hits = sum(1 for kw in thought_kws if kw in combined_user_text)
        heart_hits = sum(1 for kw in heart_kws if kw in combined_user_text)
        
        if body_hits > 0 and body_hits >= thought_hits and body_hits >= heart_hits:
            base = "body"
        elif heart_hits > 0 and heart_hits >= body_hits and heart_hits >= thought_hits:
            base = "heart"
        elif thought_hits > 0:
            base = "thought"
        else:
            # Check default behavior based on axis
            if axis == "confusion":
                base = "body" # CF-B01 (กลับมาที่จุดสัมผัส) is a very good default
            elif axis == "aversion":
                base = "thought" # AV-T01 is standard
            else:
                base = "heart" # CR-H01 is standard
                
        return axis, base, "Fallback rules applied"

    # If Gemini is not initialized, run fallback directly
    client = client or get_gemini_client()
    if not client:
        axis, base, reason = get_fallback_classification()
        return axis, base, reason

    # 3. Perform Gemini structured classification
    instruction = (
        "You are an expert mental-health classifier for a supportive chatbot. "
        "Analyze the user's text and classification history. Determine their primary emotional axis and recommended practice base.\n\n"
        "1. emotional_axis:\n"
        " - 'aversion': User doesn't want this event/feeling in the present. Keywords/phrases: anger, resistance, 'should not happen', 'cannot accept this'.\n"
        " - 'craving_disappointment': Hopes/expectations are unmet in the present. Keywords/phrases: disappointment, feeling fail, sad that expectations were not met, regret.\n"
        " - 'confusion': User is not yet aware or clear about their present state, or they write very little / have low word count (e.g. 'don't know', 'neutral', 'numb', 'blank', or extremely short inputs).\n\n"
        "2. practice_base:\n"
        " - 'body': User mentions physical stress indicators (tight chest, stiff shoulders, clenching, headache, etc.).\n"
        " - 'thought': User mentions looping thoughts, repeating sentences/questions in their head, or rushing to think.\n"
        " - 'heart': User mentions self-criticism, disappointment in themselves, emotional pain in the heart, or requires self-compassion and warmth.\n\n"
        "Return the output in JSON matching the response schema."
    )
    
    prompt = (
        f"User Thai Character Length (excluding spaces): {thai_char_length}\n"
        f"Combined User Statements:\n\"\"\"\n{combined_user_text}\n\"\"\""
    )
    
    for model in DEFAULT_GEMINI_MODELS:
        try:
            response = client.models.generate_content(
                model=model,
                contents=prompt,
                config=genai.types.GenerateContentConfig(
                    system_instruction=instruction,
                    temperature=0.0,
                    response_mime_type="application/json",
                    response_schema=PracticeSelection
                )
            )
            data = json.loads(response.text)
            axis = data.get("emotional_axis")
            base = data.get("practice_base")
            reason = data.get("reason", f"Gemini ({model}) classified")
            
            # Validate values
            if axis in ["aversion", "craving_disappointment", "confusion"] and base in ["body", "thought", "heart"]:
                print(f"🔮 [Gemini Classifier Success ({model})] Axis: {axis}, Base: {base}, Reason: {reason}")
                return axis, base, reason
        except Exception as e:
            print(f"⚠️ Gemini classifier error with model {model}: {e}")
        
    # Fallback to rules if API fails or returns invalid values
    axis, base, reason = get_fallback_classification()
    print(f"⚙️ [Fallback Classifier Success] Axis: {axis}, Base: {base}, Reason: {reason}")
    return axis, base, reason
