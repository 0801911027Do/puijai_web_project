"""Google Form / Sheets external registration and assessment webhooks."""
import json
import sqlite3
import time
from threading import Lock

from flask import Blueprint, jsonify, request
from linebot.v3.messaging import PushMessageRequest, TextMessage

from config import BASE_DIR
from database import USE_FIREBASE, db, session_store
from gemini_service import client, classify_stress_care_track
from chat_handler import (
    get_user_state,
    save_db,
    line_bot_api,
    user_states,
)

external_bp = Blueprint("external_api", __name__)

PENDING_REG_FILE = BASE_DIR / "pending_registrations.json"
pending_reg_lock = Lock()


def safe_push_message(user_id, messages):
    if not line_bot_api:
        print(f"⚠️ line_bot_api is not configured, skipping push to {user_id}")
        return
    if not isinstance(messages, list):
        messages = [messages]
    line_bot_api.push_message(PushMessageRequest(to=user_id, messages=messages))


def load_pending_registrations():
    if not PENDING_REG_FILE.exists():
        return {}
    try:
        with open(PENDING_REG_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print(f"⚠️ Error loading pending registrations: {e}")
        return {}


def save_pending_registration(display_name, registration_data):
    if not display_name:
        return
    display_name_clean = display_name.strip().lower()
    with pending_reg_lock:
        regs = load_pending_registrations()
        regs[display_name_clean] = {
            "data": registration_data,
            "timestamp": time.time(),
        }
        try:
            with open(PENDING_REG_FILE, "w", encoding="utf-8") as f:
                json.dump(regs, f, ensure_ascii=False, indent=4)
            print(f"💾 Saved pending registration for display_name: '{display_name_clean}'")
        except Exception as e:
            print(f"⚠️ Error saving pending registrations: {e}")


def check_and_apply_pending_registration(user_id, display_name):
    if not display_name:
        return False
    display_name_clean = display_name.strip().lower()

    with pending_reg_lock:
        regs = load_pending_registrations()
        if display_name_clean not in regs:
            return False
        entry = regs.pop(display_name_clean)
        try:
            with open(PENDING_REG_FILE, "w", encoding="utf-8") as f:
                json.dump(regs, f, ensure_ascii=False, indent=4)
        except Exception as e:
            print(f"⚠️ Error saving pending registrations after pop: {e}")

    data = entry.get("data", {})
    print(f"🎉 Found pending registration for '{display_name}'! Applying to user_id: {user_id}")
    state = get_user_state(user_id)
    state["display_name"] = display_name
    state["full_name"] = data.get("full_name") or data.get("ชื่อ - นามสกุล") or state.get("full_name", "")
    state["student_id"] = data.get("student_id") or data.get("รหัสนักศึกษา / รหัสพนักงาน") or state.get("student_id")
    state["faculty"] = data.get("faculty") or data.get("คณะ") or state.get("faculty", "ทั่วไป")
    state["role"] = data.get("status") or data.get("สถานะ - นักศึกษา / บุคลากร") or state.get("role", "นักศึกษา")
    state["is_registered"] = True
    state["intro_consent"] = True
    state["registration_step"] = "completed"
    save_db(user_id, state)

    try:
        push_msg = (
            f"✅ แจ้งเตือนจาก Google Form: ลงทะเบียนสำเร็จแล้ว!\n\n"
            f"ยินดีต้อนรับค่ะคุณ {state.get('full_name') or display_name}! "
            f"ปุยใจได้รับข้อมูลการลงทะเบียนเรียบร้อยแล้วนะคะ 🌿"
        )
        safe_push_message(user_id, TextMessage(text=push_msg))
    except Exception as pe:
        print(f"⚠️ Failed to push registration confirmation to {user_id}: {pe}")
    return True


def find_user_id_by_display_name(display_name):
    if not display_name:
        return None
    display_name_clean = display_name.strip().lower()

    if USE_FIREBASE and db:
        try:
            for doc in db.collection("puijai_users").stream():
                d = doc.to_dict() or {}
                db_disp = d.get("display_name")
                if db_disp and db_disp.strip().lower() == display_name_clean:
                    return doc.id
        except Exception as e:
            print(f"⚠️ Error querying Firebase by display_name: {e}")

    try:
        for uid, state_data in session_store.list_all().items():
            db_disp = (state_data or {}).get("display_name")
            if db_disp and db_disp.strip().lower() == display_name_clean:
                return uid
    except Exception as e:
        print(f"⚠️ Error querying session store by display_name: {e}")

    db_path = BASE_DIR / "sessions.db"
    if db_path.exists():
        try:
            with sqlite3.connect(str(db_path)) as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT user_id, state_json FROM user_states")
                for uid, state_json in cursor.fetchall():
                    try:
                        state_data = json.loads(state_json)
                        db_disp = state_data.get("display_name")
                        if db_disp and db_disp.strip().lower() == display_name_clean:
                            return uid
                    except Exception:
                        pass
        except Exception as e:
            print(f"⚠️ Error querying SQLite by display_name: {e}")

    for uid, state in user_states.items():
        db_disp = state.get("display_name")
        if db_disp and db_disp.strip().lower() == display_name_clean:
            return uid
    return None


def _apply_registration_fields(state, data):
    state["full_name"] = (
        data.get("full_name")
        or data.get("ชื่อ - นามสกุล")
        or data.get("ชื่อ - นามสกุล หรือ นามแฝง")
        or state.get("full_name", "")
    )
    state["faculty"] = data.get("faculty") or data.get("คณะ") or state.get("faculty", "ทั่วไป")
    state["role"] = (
        data.get("status")
        or data.get("สถานะ - นักศึกษา / บุคลากร")
        or data.get("user_role")
        or state.get("role", "นักศึกษา")
    )
    if data.get("display_name") or data.get("ชื่อบัญชี LINE"):
        state["display_name"] = data.get("display_name") or data.get("ชื่อบัญชี LINE")
    state["is_registered"] = True
    state["intro_consent"] = True
    state["registration_step"] = "completed"
    state["waiting_for_nickname"] = not bool(state.get("full_name"))


@external_bp.route("/api/external/register", methods=["GET", "POST"])
def external_register():
    if request.method == "GET":
        return jsonify(
            {
                "status": "active",
                "message": "Registration endpoint is active. Use POST to register.",
            }
        ), 200

    data = request.get_json(silent=True) or {}
    print(f"📥 Received registration request: {data}")
    if not data:
        return jsonify({"status": "error", "message": "No JSON payload provided"}), 400

    user_id = data.get("user_id") or data.get("user_id ") or data.get("user_id *")
    display_name = data.get("display_name") or data.get("display_name ") or data.get("ชื่อบัญชี LINE")

    if not user_id and not display_name:
        return jsonify({"status": "error", "message": "user_id or display_name is required"}), 400

    if not user_id:
        user_id = find_user_id_by_display_name(display_name)
        if not user_id:
            save_pending_registration(display_name, data)
            return jsonify(
                {
                    "status": "pending",
                    "message": f"User '{display_name}' not found. Registration saved to pending queue.",
                }
            ), 202

    state = get_user_state(user_id)
    _apply_registration_fields(state, data)
    save_db(user_id, state)

    try:
        push_msg = (
            f"✅ แจ้งเตือนจาก Google Form: ลงทะเบียนสำเร็จแล้ว!\n\n"
            f"ยินดีต้อนรับค่ะคุณ {state.get('full_name') or display_name or 'ผู้ใช้'}! "
            f"ปุยใจได้รับข้อมูลการลงทะเบียนเรียบร้อยแล้วนะคะ 🌿"
        )
        safe_push_message(user_id, TextMessage(text=push_msg))
    except Exception as pe:
        print(f"⚠️ Failed to push registration confirmation to {user_id}: {pe}")

    return jsonify({"status": "success", "user_id": user_id})


@external_bp.route("/api/external/st5", methods=["POST"])
def external_st5():
    data = request.get_json(silent=True) or {}
    if not data:
        return jsonify({"status": "error", "message": "No JSON payload provided"}), 400

    user_id = data.get("user_id")
    display_name = data.get("display_name")
    test_type = data.get("type", "pre")
    score_raw = data.get("score")

    if not user_id and not display_name:
        return jsonify({"status": "error", "message": "user_id or display_name is required"}), 400
    if score_raw is None:
        return jsonify({"status": "error", "message": "score is required"}), 400

    try:
        score = int(score_raw)
    except (TypeError, ValueError):
        return jsonify({"status": "error", "message": "score must be an integer"}), 400

    if not user_id:
        user_id = find_user_id_by_display_name(display_name)
        if not user_id:
            return jsonify(
                {"status": "error", "message": f"User with display name '{display_name}' not found."}
            ), 404

    state = get_user_state(user_id)
    if test_type == "pre":
        state["st5_pre"] = score
        if client:
            state["care_track"] = classify_stress_care_track(client, state.get("history", []))
    else:
        state["st5_post"] = score
    save_db(user_id, state)

    if line_bot_api:
        try:
            if test_type == "pre":
                push_msg = (
                    "ปุยใจได้รับคะแนนประเมินความเครียด ST-5 เริ่มต้นของคุณเรียบร้อยแล้วค่ะ 🌿\n\n"
                    "พิมพ์ทักทายหรือพิมพ์ 'พร้อมเริ่ม' เพื่อเริ่มคุยกับปุยใจได้เลยนะคะ ☁️"
                )
            else:
                push_msg = "ปุยใจได้รับคะแนน ST-5 รอบหลังเรียบร้อยแล้วค่ะ ขอบคุณที่สละเวลาทำแบบประเมินสุขภาพใจ 🌿"
            safe_push_message(user_id, TextMessage(text=push_msg))
        except Exception as pe:
            print(f"⚠️ Failed to push ST-5 confirmation to {user_id}: {pe}")

    return jsonify({"status": "success", "user_id": user_id})


@external_bp.route("/api/external/rq", methods=["POST"])
def external_rq():
    data = request.get_json(silent=True) or {}
    if not data:
        return jsonify({"status": "error", "message": "No JSON payload provided"}), 400

    user_id = data.get("user_id")
    display_name = data.get("display_name")
    score_raw = data.get("score")

    if not user_id and not display_name:
        return jsonify({"status": "error", "message": "user_id or display_name is required"}), 400
    if score_raw is None:
        return jsonify({"status": "error", "message": "score is required"}), 400

    try:
        score = int(score_raw)
    except (TypeError, ValueError):
        return jsonify({"status": "error", "message": "score must be an integer"}), 400

    if not user_id:
        user_id = find_user_id_by_display_name(display_name)
        if not user_id:
            return jsonify(
                {"status": "error", "message": f"User with display name '{display_name}' not found."}
            ), 404

    state = get_user_state(user_id)
    state["rq_score"] = score
    state["rq_completed"] = True
    save_db(user_id, state)

    if line_bot_api:
        try:
            push_msg = "ปุยใจได้รับคะแนนประเมิน RQ เรียบร้อยแล้วค่ะ ขอบคุณที่สละเวลาทำแบบประเมินสุขภาพใจ 🧠🌿"
            safe_push_message(user_id, TextMessage(text=push_msg))
        except Exception as pe:
            print(f"⚠️ Failed to push RQ confirmation to {user_id}: {pe}")

    return jsonify({"status": "success", "user_id": user_id})
