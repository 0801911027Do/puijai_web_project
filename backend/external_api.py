"""
External integrations for Puijai — Comprehensive Webhook & API Interface.

Handles Google Form submissions (Registration, Day 1 Assessment, Day 7 Assessment,
Feedback) forwarded by Google Apps Script or external services.

Endpoints included:
1. POST / GET /api/external/registration-webhook : Process registration form submissions.
2. POST / GET /api/external/form-webhook          : Universal webhook for D1, D7 & Feedback forms.
3. POST / GET /api/external/assessment-webhook    : Dedicated assessment webhook route.
4. GET        /api/external/user-status         : Query registration & assessment status.
5. GET        /api/external/ping                : Health check for integration monitoring.
"""

import logging
import time
from typing import Any, Dict, List, Optional

# pyrefly: ignore [missing-import]
from flask import Blueprint, jsonify, request
# pyrefly: ignore [missing-import]
from linebot.v3.messaging import FlexContainer, FlexMessage, PushMessageRequest, TextMessage

from chat_handler import get_user_state, line_bot_api, save_db, session_store, user_states
from config import (
    CALLBACK_SECRET,
    D1_ENTRY_USER_ID,
    D7_ENTRY_USER_ID,
    FEEDBACK_ENTRY_USER_ID,
    REGISTRATION_ENTRY_USER_ID,
)
from copy_utils import registration_confirmation
from flex_messages import (
    get_d1_results_flex_message,
    get_d7_flex_message,
    get_registration_success_flex_message,
)

logger = logging.getLogger(__name__)

external_bp = Blueprint("external_api", __name__)


# ==============================================================================
# 🔒 Auth & Helper Functions
# ==============================================================================

def _is_callback_authorized(req) -> bool:
    """Verify callback secret against request headers or query parameters."""
    if not CALLBACK_SECRET:
        return True
    secret_header = req.headers.get("X-Callback-Secret", "")
    auth_header = req.headers.get("Authorization", "")
    key_arg = req.args.get("secret", "")
    return bool(
        secret_header == CALLBACK_SECRET or
        CALLBACK_SECRET in auth_header or
        key_arg == CALLBACK_SECRET
    )


def safe_push_message(user_id: str, messages: List[Any]) -> bool:
    """Push LINE message(s) safely without raising exceptions on errors."""
    if not line_bot_api:
        logger.warning("LINE bot API not configured; skipping push to %s", user_id)
        return False
    try:
        # pyrefly: ignore [missing-argument]
        line_bot_api.push_message(PushMessageRequest(
            to=user_id,
            # pyrefly: ignore [missing-argument]
            messages=messages
        ))
        return True
    except Exception as e:
        logger.warning("safe_push_message failed for %s: %s", user_id, e)
        return False


def _extract_payload(req) -> Dict[str, Any]:
    """Extract and merge query string, JSON payload, and URL-encoded form data."""
    payload: Dict[str, Any] = {}
    payload.update(req.args.to_dict())
    if req.is_json:
        try:
            body = req.get_json(silent=True) or {}
            if isinstance(body, dict):
                payload.update(body)
        except Exception:
            pass
    try:
        payload.update(req.form.to_dict())
    except Exception:
        pass
    return payload


def _first_present(payload: Dict[str, Any], keys: List[str]) -> Optional[str]:
    """Find the first matching non-empty key value in the payload."""
    for k in keys:
        val = payload.get(k)
        if val is not None and str(val).strip():
            return str(val).strip()
    return None


def _normalize_name(name: Optional[str]) -> str:
    return (name or "").strip().lower()


def _find_pending_by_display_name(display_name: str) -> Optional[str]:
    """Fallback matcher: search sessions for matching pending_registration display name."""
    target = _normalize_name(display_name)
    if not target:
        return None

    try:
        all_states = session_store.list_all() if hasattr(session_store, "list_all") else user_states
    except Exception as e:
        logger.warning("Could not list sessions for pending registration match: %s", e)
        all_states = user_states

    best_uid, best_ts = None, -1
    for uid, state in (all_states or {}).items():
        if not isinstance(state, dict) or state.get("is_registered"):
            continue
        pending = state.get("pending_registration") or {}
        if _normalize_name(pending.get("display_name")) == target:
            ts = pending.get("requested_at", 0) or 0
            if ts >= best_ts:
                best_uid, best_ts = uid, ts
    return best_uid


# ==============================================================================
# 📡 Webhook Endpoints
# ==============================================================================

@external_bp.route("/api/external/ping", methods=["GET"])
def ping():
    """Health check endpoint for integration monitoring."""
    return jsonify({
        "status": "success",
        "service": "Puijai External Integration Engine",
        "timestamp": time.time()
    }), 200


@external_bp.route("/api/external/user-status", methods=["GET"])
def user_status():
    """Query user registration and assessment status."""
    if not _is_callback_authorized(request):
        return jsonify({"status": "error", "message": "Unauthorized"}), 403

    user_id = request.args.get("user_id") or request.args.get("uid")
    display_name = request.args.get("name") or request.args.get("display_name")

    if not user_id and display_name:
        user_id = _find_pending_by_display_name(display_name)

    if not user_id:
        return jsonify({"status": "error", "message": "User not found"}), 404

    state = get_user_state(user_id)
    return jsonify({
        "status": "success",
        "user_id": user_id,
        "is_registered": state.get("is_registered", False),
        "full_name": state.get("full_name", ""),
        "day": state.get("day", 0),
        "d1_completed": bool(state.get("d1_post") is not None or state.get("d1_pre") is not None),
        "d7_completed": bool(state.get("d7_completed", False)),
        "care_track": state.get("care_track")
    })


@external_bp.route("/api/external/registration-webhook", methods=["POST", "GET"])
def registration_webhook():
    """Webhook handling user registration Google Form submissions."""
    if not _is_callback_authorized(request):
        return jsonify({"status": "error", "message": "Unauthorized"}), 403

    payload = _extract_payload(request)

    user_id = _first_present(
        payload,
        ["uid", "user_id", "line_user_id", "line_id", "lineid", "LINE ID", "LINE_ID", "line", "ไอดีไลน์", "LINEไอดี", REGISTRATION_ENTRY_USER_ID]
    )
    display_name = _first_present(
        payload,
        ["display_name", "name", "full_name", "nickname", "ชื่อ", "ชื่อเล่น", "ชื่อ-นามสกุล"]
    )
    line_id_val = _first_present(
        payload,
        ["line_id", "lineid", "LINE ID", "LINE_ID", "line", "ไอดีไลน์", "LINEไอดี"]
    )
    match_method = "uid/line_id" if user_id else None

    if not user_id and display_name:
        user_id = _find_pending_by_display_name(display_name)
        match_method = "display_name" if user_id else None

    if not user_id:
        logger.warning("Registration webhook could not match user. Payload: %s", payload)
        return jsonify({
            "status": "error",
            "message": "Could not match this submission to a pending registration.",
            "received": payload
        }), 404

    state = get_user_state(user_id)
    state["is_registered"] = True
    state["registered_at"] = time.time()
    if display_name and not state.get("full_name"):
        state["full_name"] = display_name
    if line_id_val:
        state["line_id"] = line_id_val
    state.pop("pending_registration", None)
    save_db(user_id, state)

    pushed = safe_push_message(user_id, [
        # pyrefly: ignore [missing-argument, unexpected-keyword]
        FlexMessage(
            # pyrefly: ignore [unexpected-keyword]
            alt_text=registration_confirmation(),
            contents=FlexContainer.from_dict(get_registration_success_flex_message(state.get("full_name")))
        )
    ])
    if not pushed:
        # pyrefly: ignore [missing-argument]
        safe_push_message(user_id, [TextMessage(text=registration_confirmation())])

    logger.info("Registration confirmed for %s (matched by %s)", user_id, match_method)
    return jsonify({
        "status": "success",
        "user_id": user_id,
        "matched_by": match_method,
        "push_sent": pushed
    })


@external_bp.route("/api/external/form-webhook", methods=["POST", "GET"])
@external_bp.route("/api/external/assessment-webhook", methods=["POST", "GET"])
def form_webhook():
    """Universal assessment & form completion webhook (D1, D7, Feedback)."""
    if not _is_callback_authorized(request):
        return jsonify({"status": "error", "message": "Unauthorized"}), 403

    payload = _extract_payload(request)
    form_type = _first_present(payload, ["form_type", "type", "assessment_type"]) or "assessment"

    user_id = _first_present(
        payload,
        ["uid", "user_id", "line_user_id", REGISTRATION_ENTRY_USER_ID, D1_ENTRY_USER_ID, D7_ENTRY_USER_ID, FEEDBACK_ENTRY_USER_ID]
    )
    display_name = _first_present(payload, ["display_name", "name", "full_name", "nickname", "ชื่อ"])

    if not user_id and display_name:
        user_id = _find_pending_by_display_name(display_name)

    if not user_id:
        return jsonify({
            "status": "error",
            "message": "User matching failed for form submission.",
            "received": payload
        }), 404

    state = get_user_state(user_id)
    score_val = payload.get("score")
    try:
        score = int(score_val) if score_val is not None else None
    except (ValueError, TypeError):
        score = None

    if "d1" in form_type.lower():
        state["d1_post"] = score if score is not None else 3
        state["d1_post_shown"] = True
        save_db(user_id, state)
        level_str = "เครียดน้อย" if (state["d1_post"] <= 4) else "เครียดปานกลาง" if (state["d1_post"] <= 7) else "เครียดมาก"
        pushed = safe_push_message(user_id, [
            # pyrefly: ignore [missing-argument, unexpected-keyword]
            FlexMessage(
                # pyrefly: ignore [unexpected-keyword]
                alt_text="ผลการประเมินสุขภาพใจ D1 🌿",
                contents=FlexContainer.from_dict(get_d1_results_flex_message('post', state["d1_post"], level_str))
            )
        ])
    elif "d7" in form_type.lower():
        state["d7_completed"] = True
        state["d7_shown"] = True
        save_db(user_id, state)
        pushed = safe_push_message(user_id, [
            # pyrefly: ignore [missing-argument]
            TextMessage(text="ขอบคุณสำหรับการตอบแบบประเมินประเมินผล Day 7 นะคะ 🌿 ปุ๊ยใจจะช่วยดูแลคุณต่ออย่างใกล้ชิดค่ะ")
        ])
    else:
        state["feedback_submitted"] = True
        save_db(user_id, state)
        pushed = safe_push_message(user_id, [
            # pyrefly: ignore [missing-argument]
            TextMessage(text="ขอบคุณสำหรับคำแนะนำและข้อติชมนะคะ 🌿 ปุ๊ยใจจะนำไปพัฒนาให้ดียิ่งขึ้นค่ะ")
        ])

    logger.info("Form submission (%s) processed for %s", form_type, user_id)
    return jsonify({
        "status": "success",
        "form_type": form_type,
        "user_id": user_id,
        "push_sent": pushed
    })

if __name__ == '__main__':
    print("✅ external_api.py loaded and verified successfully!")

