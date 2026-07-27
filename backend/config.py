import logging
import os
import sys
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import quote

# pyrefly: ignore [missing-import]
from dotenv import load_dotenv

logger = logging.getLogger(__name__)

# Fix UnicodeEncodeError (Emoji) in Windows stdout/stderr
if sys.stdout.encoding != 'utf-8':
    # pyrefly: ignore [missing-attribute]
    sys.stdout.reconfigure(encoding='utf-8')
if sys.stderr.encoding != 'utf-8':
    # pyrefly: ignore [missing-attribute]
    sys.stderr.reconfigure(encoding='utf-8')

# ==============================================================================
# Paths & Environment Setup
# ==============================================================================
BASE_DIR = Path(__file__).resolve().parent
ROOT_ENV = BASE_DIR / '.env'
BACKEND_ENV = BASE_DIR / 'backend' / '.env'

if ROOT_ENV.exists():
    load_dotenv(dotenv_path=ROOT_ENV)
    logger.info("Loaded environment from %s", ROOT_ENV)
elif BACKEND_ENV.exists():
    load_dotenv(dotenv_path=BACKEND_ENV)
    logger.info("Loaded environment from %s", BACKEND_ENV)
else:
    load_dotenv()
    logger.warning("No .env file found in root or backend; using environment defaults.")

# ==============================================================================
# API Keys & Integration Settings
# ==============================================================================
LINE_CHANNEL_ACCESS_TOKEN: Optional[str] = os.getenv('LINE_CHANNEL_ACCESS_TOKEN')
LINE_CHANNEL_SECRET: Optional[str] = os.getenv('LINE_CHANNEL_SECRET')
WEBHOOK_URL: str = os.getenv('WEBHOOK_URL', 'https://interactive-urgingly-delana.ngrok-free.dev/webhook')
BASE_URL: str = os.getenv('BASE_URL', 'https://interactive-urgingly-delana.ngrok-free.dev')

GEMINI_API_KEY: Optional[str] = os.getenv('GEMINI_API_KEY')
GEMINI_MODEL: str = os.getenv('GEMINI_MODEL', 'gemini-2.0-flash')
FIRESTORE_ENABLED: bool = os.getenv('FIRESTORE_ENABLED', 'true').lower() == 'true'
FIRESTORE_DATABASE_ID: str = os.getenv('FIRESTORE_DATABASE_ID', 'default')

# Security Keys for Callback Verification and Admin Console Access
ADMIN_API_KEY: str = os.getenv('ADMIN_API_KEY', 'puijai_admin_secret_key_2026')
CALLBACK_SECRET: str = os.getenv('CALLBACK_SECRET', 'puijai_callback_secret_token')

# ==============================================================================
# Google Form Configuration
# ==============================================================================
GOOGLE_FORM_REGISTRATION_URL: str = os.getenv(
    'GOOGLE_FORM_REGISTRATION_URL',
    'https://docs.google.com/forms/d/e/1FAIpQLSf2PLlgDGOkaPVeintASUIPYsH9_l5kzpn_V5sUM2rW5TUiwA/viewform'
)
GOOGLE_FORM_D1_URL: str = os.getenv(
    'GOOGLE_FORM_D1_URL',
    'https://docs.google.com/forms/d/e/1FAIpQLSdWRkj30Y5LvZBa5LG3ojsUaziHg0YKsMA3rmzXRuCZXwydSA/viewform?usp=dialog'
)
GOOGLE_FORM_D7_URL: str = os.getenv(
    'GOOGLE_FORM_D7_URL',
    'https://docs.google.com/forms/d/e/1FAIpQLSchTcCBae1-R3e8SOFbM2zBSDNcgVncnQfEFv_VyA2vy1_5wA/viewform?usp=dialog'
)
GOOGLE_FORM_FEEDBACK_URL: str = os.getenv(
    'GOOGLE_FORM_FEEDBACK_URL',
    'https://docs.google.com/forms/d/e/1FAIpQLSfisMbf0jImV0eK3i7lJMY-nsjFMmb_4iZpPz27WjZqzMZHzA/viewform?usp=dialog'
)

REGISTRATION_ENTRY_USER_ID: str = os.getenv('REGISTRATION_ENTRY_USER_ID', 'entry.987654321')
REGISTRATION_ENTRY_DISPLAY_NAME: str = os.getenv('REGISTRATION_ENTRY_DISPLAY_NAME', 'entry.161735261')

D1_ENTRY_USER_ID: str = os.getenv('D1_ENTRY_USER_ID', 'entry.333333333')
D1_ENTRY_DISPLAY_NAME: str = os.getenv('D1_ENTRY_DISPLAY_NAME', 'entry.444444444')

D7_ENTRY_USER_ID: str = os.getenv('D7_ENTRY_USER_ID', 'entry.555555555')
D7_ENTRY_DISPLAY_NAME: str = os.getenv('D7_ENTRY_DISPLAY_NAME', 'entry.666666666')

FEEDBACK_ENTRY_USER_ID: str = os.getenv('FEEDBACK_ENTRY_USER_ID', 'entry.777777777')
FEEDBACK_ENTRY_DISPLAY_NAME: str = os.getenv('FEEDBACK_ENTRY_DISPLAY_NAME', 'entry.888888888')

P_MOS_PHONE: str = os.getenv('P_MOS_PHONE', '0812345678')

def format_google_form_url(base_url: str, params: Dict[str, Any]) -> str:
    """Format Google Form prefilled URL by attaching specified parameters cleanly."""
    if '?' in base_url:
        base_url = base_url.split('?')[0]
    query_parts = ["usp=pp_url"]
    for k, v in params.items():
        query_parts.append(f"{k}={quote(str(v))}")
    return f"{base_url}?{'&'.join(query_parts)}"

def get_registration_url(user_id: str, display_name: Optional[str]) -> str:
    """Generate prefilled Google Form URL for user registration."""
    params = {
        REGISTRATION_ENTRY_USER_ID: user_id,
        REGISTRATION_ENTRY_DISPLAY_NAME: display_name or ""
    }
    return format_google_form_url(GOOGLE_FORM_REGISTRATION_URL, params)

def get_d1_url(user_id: str, display_name: Optional[str]) -> str:
    """Generate prefilled Google Form URL for Day-1 assessment."""
    params = {
        D1_ENTRY_USER_ID: user_id,
        D1_ENTRY_DISPLAY_NAME: display_name or ""
    }
    return format_google_form_url(GOOGLE_FORM_D1_URL, params)

def get_d7_url(user_id: str, display_name: Optional[str]) -> str:
    """Generate prefilled Google Form URL for Day-7 assessment."""
    params = {
        D7_ENTRY_USER_ID: user_id,
        D7_ENTRY_DISPLAY_NAME: display_name or ""
    }
    return format_google_form_url(GOOGLE_FORM_D7_URL, params)

def get_feedback_url(user_id: str, display_name: Optional[str]) -> str:
    """Generate prefilled Google Form URL for general feedback."""
    params = {
        FEEDBACK_ENTRY_USER_ID: user_id,
        FEEDBACK_ENTRY_DISPLAY_NAME: display_name or ""
    }
    return format_google_form_url(GOOGLE_FORM_FEEDBACK_URL, params)

# Files & Database Paths
METRICS_FILE = BASE_DIR / 'metrics.json'
CACHE_FILE = BASE_DIR / 'cache.json'
SESSIONS_DB_PATH = str(BASE_DIR / 'sessions.db')

# Default user state definition
DEFAULT_STATE = {
    "is_registered": False,
    "is_suicidal": False,
    "claimed_by": None,
    "full_name": "",
    "role": "นักศึกษา",
    "faculty": "ทั่วไป",
    "risk_level": "green",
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
    "d1_pre": None,
    "d1_post": None,
    "d1_temp": None,
    "d1_pre_shown": False,
    "d1_post_shown": False,
    "d7_shown": False,
    "d7_completed": False,
    "history": [],
    "care_track": None,
    "stress_category": None,
    "user_profile": "",
    "active_practice": None,
    "practice_step": 0,
    "suggested_practice": None,
    "waiting_for_nickname": False,
    "chatted_days": [],
    "waiting_for_skip_check": False,
    "skip_check_target": None,
    "primary_stressor": None,
    "state_feeling": None,
    "coping_strategy": None
}

# Chatbot Core Constants
D1_QUESTIONS = {
    1: "1. มีปัญหาการนอน นอนไม่หลับหรือนอนมาก",
    2: "2. มีสมาธิน้อยลง",
    3: "3. หงุดหงิด / กระวนกระวาย / ว้าวุ่นใจ",
    4: "4. รู้สึกเบื่อ เซ็ง",
    5: "5. ไม่อยากพบปะผู้คน"
}

DAILY_TASKS = {
    1: {"task": "ลองอบกอดตัวเองและฝึกสร้างนิสัยรักตัวเอง พร้อมเข้าใจความเป็นคุณ"},
    2: {"task": "ฝึกมีสติ 3 นาที"},
    3: {"task": "Golden Circle"},
    4: {"task": "Wounded Story Tellers"},
    5: {"task": "เด็กน้อยในใจ"},
    6: {"task": "Random act of Kindness"},
    7: {"task": "Gratitude Letter"}
}
