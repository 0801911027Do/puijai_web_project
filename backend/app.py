import json
import logging
import os
import sqlite3
import sys
import time

# Prevent debugpy AttributeError on Windows
if not hasattr(sys, 'real_prefix'):
    # pyrefly: ignore [missing-attribute]
    sys.real_prefix = sys.prefix

# Ensure backend directory is in python module search path
backend_dir = os.path.dirname(os.path.abspath(__file__))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

# pyrefly: ignore [missing-import]
from flask import Flask, jsonify, render_template, request, send_from_directory
# pyrefly: ignore [untyped-import]
from flask_cors import CORS
# pyrefly: ignore [missing-import]
from linebot.v3.exceptions import InvalidSignatureError
# pyrefly: ignore [missing-import]
from linebot.v3.messaging import FlexContainer, FlexMessage, PushMessageRequest, TextMessage

from chat_handler import (
    consolidate_history,
    get_puijai_instruction,
    get_user_state,
    handler,
    line_bot_api,
    save_db,
    user_states,
)
from config import (
    ADMIN_API_KEY,
    CALLBACK_SECRET,
    GOOGLE_FORM_REGISTRATION_URL,
    REGISTRATION_ENTRY_USER_ID,
    SESSIONS_DB_PATH,
    get_d7_url,
    get_registration_url,
)
from copy_utils import registration_welcome_text
from database import USE_FIREBASE, db, session_store
from external_api import external_bp
from flex_messages import get_d1_results_flex_message, get_d7_flex_message, get_homework_flex_message
from gemini_service import (
    classify_stress_care_track,
    client,
    generate_content_with_fallback,
    load_metrics,
)

logger = logging.getLogger(__name__)

# Import NotebookLM Service safely if available
try:
    # pyrefly: ignore [missing-import]
    import notebook_service as ns
except ImportError:
    ns = None

# Initialize Flask App
app = Flask(__name__, static_folder="static")
CORS(app)
app.register_blueprint(external_bp)

PERF_DB_PATH = os.path.join(os.path.dirname(__file__), 'perf_metrics.db')
STATIC_NOTEBOOK_DIR = os.path.join(app.root_path, "static", "notebook")


# ==============================================================================
# 🔒 Security & Helper Functions
# ==============================================================================

def is_admin_authorized(req) -> bool:
    """Verify admin authorization token or local access permissions."""
    auth_header = req.headers.get("Authorization", "")
    key_arg = req.args.get("api_key", "")
    header_key = req.headers.get("X-Admin-API-Key", "")
    if ADMIN_API_KEY and (ADMIN_API_KEY in auth_header or key_arg == ADMIN_API_KEY or header_key == ADMIN_API_KEY):
        return True
    if app.debug:
        return True
    ip = req.remote_addr or ""
    if ip in ["127.0.0.1", "localhost", "::1"] or ip.startswith(("10.", "192.168.", "172.")):
        return True
    return False


def is_callback_authorized(req) -> bool:
    """Verify callback secret for incoming webhook requests."""
    if not CALLBACK_SECRET:
        return True
    secret_header = req.headers.get("X-Callback-Secret", "")
    auth_header = req.headers.get("Authorization", "")
    key_arg = req.args.get("secret", "")
    if CALLBACK_SECRET and (secret_header == CALLBACK_SECRET or CALLBACK_SECRET in auth_header or key_arg == CALLBACK_SECRET):
        return True
    return False


def _get_all_user_states() -> dict:
    """Safely fetch all user states from active session store or fallback dictionary."""
    try:
        if hasattr(session_store, "list_all"):
            return session_store.list_all()
    except Exception as e:
        logger.warning("Error fetching sessions from store: %s", e)
    return user_states


def init_perf_db() -> None:
    """Initialize local SQLite performance metrics table."""
    try:
        with sqlite3.connect(PERF_DB_PATH) as conn:
            c = conn.cursor()
            c.execute('''
                CREATE TABLE IF NOT EXISTS perf_metrics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL,
                    remote TEXT,
                    payload TEXT
                )
            ''')
            conn.commit()
    except Exception as e:
        logger.warning("Failed to initialize perf DB: %s", e)


def _cleanup_legacy_files() -> None:
    """Automatically purge legacy zero-byte and unused files/folders from workspace."""
    base_dir = os.path.dirname(os.path.abspath(__file__))
    root_dir = os.path.dirname(base_dir)
    legacy_rel_paths = [
        os.path.join(base_dir, "convert_script.py"),
        os.path.join(base_dir, "inspect_chat_handler.py"),
        os.path.join(base_dir, "student-lifecycle-management.code-workspace"),
        os.path.join(base_dir, "pyrefly.toml"),
        os.path.join(base_dir, "critical-cli.log"),
        os.path.join(base_dir, "scripts", "build-critical.js"),
        os.path.join(base_dir, "app.js"),
        os.path.join(base_dir, "appsscript.json"),
        os.path.join(base_dir, "src", "dashboard.js"),
        os.path.join(base_dir, "src", "styles.css"),
        os.path.join(root_dir, "appsscript.json"),
        os.path.join(root_dir, ".clasp.json"),
        os.path.join(root_dir, ".claspignore"),
    ]
    for filepath in legacy_rel_paths:
        if os.path.exists(filepath):
            try:
                os.remove(filepath)
            except Exception:
                pass
    for dirpath in [os.path.join(base_dir, "src"), os.path.join(base_dir, "tests"), os.path.join(base_dir, "reports")]:
        if os.path.exists(dirpath):
            try:
                os.rmdir(dirpath)
            except Exception:
                pass


init_perf_db()
_cleanup_legacy_files()


# ==============================================================================
# 📊 Analytics & Dashboard API
# ==============================================================================

@app.route('/')
def home():
    try:
        return render_template('dashboard.html')
    except Exception:
        return jsonify({"status": "active", "message": "Puijai Server & NotebookLM Engine Running"}), 200


@app.route('/api/metrics', methods=['GET'])
def get_metrics():
    metrics = load_metrics()
    return jsonify(metrics)


@app.route('/api/dashboard/stats', methods=['GET'])
def dashboard_stats():
    if not is_admin_authorized(request):
        return jsonify({"status": "error", "message": "Unauthorized admin access"}), 403

    all_states = _get_all_user_states()
    total_users = len(all_states)
    registered_users = sum(1 for s in all_states.values() if s.get("is_registered"))

    track_counts = {
        "ความตึงเครียดจากการเรียนหรือทำงาน": 0,
        "ความเหงาและปัญหาความสัมพันธ์": 0,
        "ความกังวลใจและสุขภาพ": 0,
        "ความเครียดทั่วไป": 0
    }

    high_risk_count = 0
    completed_30_days = 0

    for state in all_states.values():
        track = state.get("care_track")
        if track in track_counts:
            track_counts[track] += 1
        else:
            track_counts["ความเครียดทั่วไป"] += 1

        if state.get("is_suicidal") or state.get("risk_level") in ["red", "orange"]:
            high_risk_count += 1

        if state.get("day", 1) >= 30:
            completed_30_days += 1

    stats = {
        "total_users": total_users,
        "registered_users": registered_users,
        "high_risk_users": high_risk_count,
        "completed_30_days": completed_30_days,
        "care_tracks": track_counts
    }

# ==============================================================================
# 🚨 Human Psychologist Takeover API
# ==============================================================================

@app.route('/api/takeover/list', methods=['GET'])
def takeover_list():
    if not is_admin_authorized(request):
        return jsonify({"status": "error", "message": "Unauthorized admin access"}), 403

    all_states = _get_all_user_states()
    users = []
    for uid, state in (all_states or {}).items():
        if isinstance(state, dict) and (state.get("is_suicidal") or state.get("claimed_by")):
            users.append({
                "user_id": uid,
                "full_name": state.get("full_name") or f"ผู้ใช้ ({uid[:5]})",
                "day": state.get("day", 1),
                "care_track": state.get("care_track") or "ไม่ระบุ",
                "claimed_by": state.get("claimed_by"),
                "is_suicidal": state.get("is_suicidal", False),
                "role": state.get("role", "นักศึกษา"),
                "faculty": state.get("faculty", "ทั่วไป"),
                "risk_level": state.get("risk_level", "green")
            })

    return jsonify({"status": "success", "users": users})


@app.route('/api/takeover/claim', methods=['POST'])
def takeover_claim():
    if not is_admin_authorized(request):
        return jsonify({"status": "error", "message": "Unauthorized admin access"}), 403

    data = request.json or {}
    user_id = data.get('user_id')
    if not user_id:
        return jsonify({"status": "error", "message": "Missing user_id"}), 400

    state = get_user_state(user_id)
    state["claimed_by"] = "นักจิตวิทยาคลินิก (Human)"
    save_db(user_id, state)
    return jsonify({"status": "success", "message": f"Claimed user {user_id}."})


@app.route('/api/takeover/release', methods=['POST'])
def takeover_release():
    if not is_admin_authorized(request):
        return jsonify({"status": "error", "message": "Unauthorized admin access"}), 403

    data = request.json or {}
    user_id = data.get('user_id')
    if not user_id:
        return jsonify({"status": "error", "message": "Missing user_id"}), 400

    state = get_user_state(user_id)
    state["claimed_by"] = None
    state["is_suicidal"] = False
    state["risk_level"] = "green"
    save_db(user_id, state)
    return jsonify({"status": "success", "message": f"Released user {user_id}."})


@app.route('/api/takeover/history', methods=['GET'])
def takeover_history():
    if not is_admin_authorized(request):
        return jsonify({"status": "error", "message": "Unauthorized admin access"}), 403

    user_id = request.args.get('user_id')
    if not user_id:
        return jsonify({"status": "error", "message": "Missing user_id"}), 400

    state = get_user_state(user_id)
    return jsonify({
        "status": "success",
        "full_name": state.get("full_name") or f"ผู้ใช้ ({user_id[:5]})",
        "history": state.get("history", [])
    })


@app.route('/api/takeover/send_message', methods=['POST'])
def takeover_send_message():
    if not is_admin_authorized(request):
        return jsonify({"status": "error", "message": "Unauthorized admin access"}), 403

    data = request.json or {}
    user_id = data.get('user_id')
    text = data.get('text', '').strip()

    if not user_id or not text:
        return jsonify({"status": "error", "message": "Missing user_id or text"}), 400

    state = get_user_state(user_id)
    if "history" not in state:
        state["history"] = []

    state["history"].append({"role": "model", "text": f"[นักจิตวิทยา]: {text}"})
    state["history"] = consolidate_history(state["history"])
    save_db(user_id, state)

    try:
        if line_bot_api:
            # pyrefly: ignore [missing-argument]
            line_bot_api.push_message(PushMessageRequest(
                to=user_id,
                # pyrefly: ignore [missing-argument]
                messages=[TextMessage(text=text)]
            ))
            return jsonify({"status": "success", "message": "Message sent to user via LINE."})
        else:
            return jsonify({"status": "warning", "message": "LINE bot API not configured, message saved to DB."})
    except Exception as e:
        logger.error("Push message failed for %s: %s", user_id, e)
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route('/api/takeover/send_mindful', methods=['POST'])
def takeover_send_mindful():
    """Send Mindful Activity Flex Card (กิจกรรมพักใจ) to a specific user during takeover."""
    if not is_admin_authorized(request):
        return jsonify({"status": "error", "message": "Unauthorized admin access"}), 403

    data = request.json or {}
    user_id = data.get('user_id')

    if not user_id:
        return jsonify({"status": "error", "message": "Missing user_id"}), 400

    state = get_user_state(user_id)
    day = state.get("day", 1)
    
    flex_dict = get_homework_flex_message(day)
    task_text = "ลองอบกอดตัวเองและฝึกสร้างนิสัยรักตัวเอง พร้อมเข้าใจความเป็นคุณ"
    try:
        from activities.night import daily_tasks
        task_info = daily_tasks.get(day, {})
        if task_info.get("task"):
            task_text = task_info["task"]
    except Exception:
        pass

    if "history" not in state:
        state["history"] = []

    activity_log_text = f"[นักจิตวิทยา]: ✨ ส่งการ์ดกิจกรรมพักใจ (Day {day}): {task_text}"
    state["history"].append({"role": "model", "text": activity_log_text})
    state["history"] = consolidate_history(state["history"])
    save_db(user_id, state)

    try:
        if line_bot_api and flex_dict:
            flex_msg = FlexMessage(
                alt_text=f"✨ กิจกรรมพักใจ (Day {day})",
                contents=FlexContainer.from_dict(flex_dict)
            )
            line_bot_api.push_message(PushMessageRequest(
                to=user_id,
                messages=[flex_msg]
            ))
            return jsonify({"status": "success", "message": f"Mindful activity (Day {day}) card sent via LINE.", "day": day})
        else:
            return jsonify({"status": "warning", "message": "LINE bot API not configured, activity logged in session DB.", "day": day})
    except Exception as e:
        logger.error("Push mindful activity card failed for %s: %s", user_id, e)
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route('/api/takeover/send_short_care', methods=['POST'])
def takeover_send_short_care():
    """Send Short Self-Care Flex Card (กิจกรรมชวนดูแลใจสั้นๆ) to a specific user during takeover."""
    if not is_admin_authorized(request):
        return jsonify({"status": "error", "message": "Unauthorized admin access"}), 403

    data = request.json or {}
    user_id = data.get('user_id')
    practice_code = data.get('practice_code', 'AV-B01')

    if not user_id:
        return jsonify({"status": "error", "message": "Missing user_id"}), 400

    from activities.practice_library import PRACTICES, get_practice_offer_flex
    
    practice_info = PRACTICES.get(practice_code, {})
    title = practice_info.get("title", practice_code)
    flex_dict = get_practice_offer_flex(practice_code)

    state = get_user_state(user_id)
    if "history" not in state:
        state["history"] = []

    activity_log_text = f"[นักจิตวิทยา]: 🌿 ส่งการ์ดชวนดูแลใจสั้นๆ ({title})"
    state["history"].append({"role": "model", "text": activity_log_text})
    state["history"] = consolidate_history(state["history"])
    save_db(user_id, state)

    try:
        if line_bot_api and flex_dict:
            flex_msg = FlexMessage(
                alt_text=f"🌿 ชวนดูแลใจสั้นๆ: {title}",
                contents=FlexContainer.from_dict(flex_dict)
            )
            line_bot_api.push_message(PushMessageRequest(
                to=user_id,
                messages=[flex_msg]
            ))
            return jsonify({"status": "success", "message": f"Short self-care practice ({practice_code}) card sent via LINE.", "practice_code": practice_code})
        else:
            return jsonify({"status": "warning", "message": "LINE bot API not configured, activity logged in session DB.", "practice_code": practice_code})
    except Exception as e:
        logger.error("Push short care card failed for %s: %s", user_id, e)
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route('/api/cron_reminder', methods=['GET', 'POST'])
def cron_reminder():
    """Trigger daily push notifications (morning, night, mindful, or short self-care push)."""
    if not is_admin_authorized(request):
        return jsonify({"status": "error", "message": "Unauthorized admin access"}), 403

    reminder_type = request.args.get('type', 'morning')
    all_states = _get_all_user_states()
    pushed_count = 0
    total_users = len(all_states)

    for uid, state in (all_states or {}).items():
        day = state.get("day", 1)
        if reminder_type == "morning":
            push_msg = TextMessage(text=f"☀️ อรุณสวัสดิ์ค่ะ วันนี้เป็น Day {day} แล้วนะ ปุยใจแวะมาส่งพลังบวกให้คุณ พร้อมลุยไปด้วยกันค่ะ 🌿")
        elif reminder_type in ["short_care", "short", "care_short", "practice"]:
            from activities.practice_library import get_practice_offer_flex
            flex_dict = get_practice_offer_flex("AV-B01")
            if flex_dict:
                push_msg = FlexMessage(
                    alt_text="🌿 ชวนดูแลใจสั้นๆ (AV-B01: คลายกายที่กำลังต้าน)",
                    contents=FlexContainer.from_dict(flex_dict)
                )
            else:
                push_msg = TextMessage(text="🌿 ชวนดูแลใจสั้นๆ: ลองกลับมารู้สึกถึงร่างกาย และผ่อนคลายความตึงเครียดดูนะคะ 🌿")
        elif reminder_type in ["mindful", "activity", "resting"]:
            flex_dict = get_homework_flex_message(day)
            if flex_dict:
                push_msg = FlexMessage(
                    alt_text=f"✨ กิจกรรมพักใจ (Day {day})",
                    contents=FlexContainer.from_dict(flex_dict)
                )
            else:
                push_msg = TextMessage(text=f"✨ กิจกรรมพักใจ (Day {day}): ชวนผ่อนคลายและดูแลจิตใจตนเองนะคะ 🌿")
        else:  # night push
            push_msg = TextMessage(text=f"🌙 สวัสดีตอนค่ำค่ะ วันนี้เหนื่อยไหมคะ ปุยใจมาชวนผ่อนคลายความเครียดก่อนนอนกันค่ะ 🌿")

        try:
            if line_bot_api:
                line_bot_api.push_message(PushMessageRequest(to=uid, messages=[push_msg]))
            pushed_count += 1
        except Exception as e:
            logger.warning("Push reminder failed for %s: %s", uid, e)

    return jsonify({
        "status": "success",
        "pushed_count": pushed_count,
        "total_users": total_users,
        "type": reminder_type
    })


# ==============================================================================
# 💬 Web Chat & AI Interactive Simulator API
# ==============================================================================

@app.route('/api/chat', methods=['POST'])
def api_web_chat():
    """Interactive Web Chat API endpoint allowing real-time AI conversation with PuiJai."""
    data = request.get_json(silent=True) or {}
    user_id = str(data.get('user_id') or 'web_user_demo').strip()
    user_text = str(data.get('message') or '').strip()
    button_id = data.get('button_id')

    if not user_text and not button_id:
        return jsonify({"status": "error", "message": "Missing message text"}), 400

    try:
        from chat_handler import process_web_chat_message
        res = process_web_chat_message(user_id=user_id, user_text=user_text, button_id=button_id)
        return jsonify(res)
    except Exception as e:
        logger.error("Error processing web chat message for %s: %s", user_id, e)
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route('/api/chat/history', methods=['GET'])
def api_web_chat_history():
    """Retrieve chat history and session metadata for web chat client."""
    user_id = request.args.get('user_id', 'web_user_demo').strip()
    state = get_user_state(user_id)
    return jsonify({
        "status": "success",
        "user_id": user_id,
        "full_name": state.get("full_name") or f"ผู้ใช้ ({user_id[:5]})",
        "day": state.get("day", 1),
        "claimed_by": state.get("claimed_by"),
        "is_suicidal": state.get("is_suicidal", False),
        "history": state.get("history", [])
    })


@app.route('/api/chat/reset', methods=['POST'])
def api_web_chat_reset():
    """Reset user session and chat history for web testing."""
    data = request.get_json(silent=True) or {}
    user_id = str(data.get('user_id') or 'web_user_demo').strip()
    state = get_user_state(user_id)
    state["history"] = []
    state["conversation_turns"] = 0
    state["day"] = 1
    state["claimed_by"] = None
    state["is_suicidal"] = False
    state["risk_level"] = "green"
    save_db(user_id, state)
    return jsonify({"status": "success", "message": f"Successfully reset conversation history for {user_id}."})


# ==============================================================================
# 🟢 Webhook Handler for LINE OA
# ==============================================================================

@app.route("/webhook", methods=['POST'])
def callback():
    signature = request.headers.get('X-Line-Signature')
    body = request.get_data(as_text=True)
    if not signature and os.getenv('LINE_CHANNEL_SECRET'):
        return jsonify({"status": "error", "message": "Missing X-Line-Signature header"}), 400
    try:
        handler.handle(body, signature)
    except InvalidSignatureError:
        logger.warning("Invalid LINE Signature detected; rejecting request.")
        return jsonify({"status": "error", "message": "Invalid signature"}), 400
    except Exception as e:
        logger.warning("Webhook processing warning: %s", e)
        return 'OK', 200
    return 'OK'


# ==============================================================================
# 📚 NotebookLM / Knowledge Base Integration Endpoints
# ==============================================================================

@app.route("/notebook")
def notebook_page():
    return send_from_directory(STATIC_NOTEBOOK_DIR, "index.html")


@app.route("/api/notebook/sources", methods=["GET"])
def get_notebook_sources():
    if ns and hasattr(ns, "list_sources"):
        sources = ns.list_sources()
        return jsonify({"status": "success", "sources": sources})
    return jsonify({"status": "success", "sources": []})


@app.route("/api/notebook/add-url", methods=["POST"])
def add_notebook_url():
    data = request.get_json() or {}
    url = data.get("url", "").strip()
    if not url:
        return jsonify({"status": "error", "message": "URL is required"}), 400
    if ns and hasattr(ns, "process_url_source"):
        source_info = ns.process_url_source(url)
        return jsonify({"status": "success", "message": f"Ingested {url}", "source": source_info})
    return jsonify({"status": "error", "message": "NotebookLM service unavailable"}), 503


if __name__ == '__main__':
    port = int(os.getenv("PORT", 5000))
    logger.info("Puijai Server & NotebookLM Web App running on http://127.0.0.1:%d", port)
    app.run(host="0.0.0.0", port=port, debug=True)