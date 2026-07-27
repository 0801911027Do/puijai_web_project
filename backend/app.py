import os
import sys
import time
import json
import sqlite3

# Ensure backend directory is in python module search path
backend_dir = os.path.dirname(os.path.abspath(__file__))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from flask import Flask, request, jsonify, render_template, render_template_string, send_from_directory
# pyrefly: ignore [untyped-import]
from flask_cors import CORS
from linebot.v3.messaging import TextMessage, FlexMessage, FlexContainer, PushMessageRequest
from linebot.v3.exceptions import InvalidSignatureError

from config import (
    GOOGLE_FORM_REGISTRATION_URL, 
    REGISTRATION_ENTRY_USER_ID, 
    get_registration_url, 
    get_rq_url, 
    SESSIONS_DB_PATH,
    ADMIN_API_KEY,
    CALLBACK_SECRET
)
from database import USE_FIREBASE, db, session_store
from gemini_service import client, generate_content_with_fallback, load_metrics, classify_stress_care_track
from flex_messages import get_st5_results_flex_message, get_rq_flex_message
from copy_utils import registration_welcome_text
from chat_handler import (
    # pyrefly: ignore [missing-module-attribute]
    handler,
    # pyrefly: ignore [missing-module-attribute]
    line_bot_api,
    # pyrefly: ignore [missing-module-attribute]
    get_user_state,
    # pyrefly: ignore [missing-module-attribute]
    user_states,
    # pyrefly: ignore [missing-module-attribute]
    consolidate_history,
    # pyrefly: ignore [missing-module-attribute]
    get_puijai_instruction,
    # pyrefly: ignore [missing-module-attribute]
    save_db
)

# Import NotebookLM Service for integrated functionality
import notebook_service as ns

# Initialize Flask App
app = Flask(__name__, static_folder="static")
CORS(app)

from external_api import external_bp

app.register_blueprint(external_bp)

PERF_DB_PATH = os.path.join(os.path.dirname(__file__), 'perf_metrics.db')
STATIC_NOTEBOOK_DIR = os.path.join(app.root_path, "static", "notebook")

# =========================================
# 🔒 SECURITY & AUTHORIZATION HELPERS
# =========================================

def is_admin_authorized(req):
    auth_header = req.headers.get("Authorization", "")
    key_arg = req.args.get("api_key", "")
    header_key = req.headers.get("X-Admin-API-Key", "")
    if ADMIN_API_KEY and (ADMIN_API_KEY in auth_header or key_arg == ADMIN_API_KEY or header_key == ADMIN_API_KEY):
        return True
    if req.remote_addr in ["127.0.0.1", "localhost", "::1"] and not req.headers.get("X-Forwarded-For"):
        return True
    return False

def is_callback_authorized(req):
    if not CALLBACK_SECRET:
        return True
    secret_header = req.headers.get("X-Callback-Secret", "")
    auth_header = req.headers.get("Authorization", "")
    key_arg = req.args.get("secret", "")
    if CALLBACK_SECRET and (secret_header == CALLBACK_SECRET or CALLBACK_SECRET in auth_header or key_arg == CALLBACK_SECRET):
        return True
    if req.remote_addr in ["127.0.0.1", "localhost", "::1"] and not req.headers.get("X-Forwarded-For"):
        return True
    return False

def init_perf_db():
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
        print(f"⚠️ Failed to init perf DB: {e}")

# Initialize Performance DB at startup
init_perf_db()

# =========================================
# 📊 API สำหรับนักวิจัย & แดชบอร์ด (ANALYTICS)
# =========================================

@app.route('/api/analytics', methods=['GET'])
def get_analytics():
    if not is_admin_authorized(request):
        return jsonify({"status": "error", "message": "Unauthorized admin access"}), 403

    try:
        all_states = session_store.list_all()
    except Exception as e:
        print(f"⚠️ Error listing sessions for analytics: {e}")
        all_states = user_states

    total_users = len(all_states)
    active_users = 0
    completed_loops = 0
    
    risk_distribution = {"green": 0, "yellow": 0, "red": 0}
    care_track_distribution = {
        "academic": 0,
        "relationship": 0,
        "health": 0,
        "general": 0
    }
    
    for uid, d in all_states.items():
        day = d.get("day", 0)
        if day >= 7:
            completed_loops += 1
        else:
            active_users += 1
            
        risk = d.get("risk_level", "green")
        if risk in risk_distribution:
            risk_distribution[risk] += 1
        else:
            risk_distribution["green"] += 1
            
        track = d.get("care_track")
        if track == "ความตึงเครียดจากการเรียนหรือทำงาน":
            care_track_distribution["academic"] += 1
        elif track == "ความเหงาและปัญหาความสัมพันธ์":
            care_track_distribution["relationship"] += 1
        elif track == "ความกังวลใจและสุขภาพ":
            care_track_distribution["health"] += 1
        else:
            care_track_distribution["general"] += 1

    sys_metrics = load_metrics()
    
    return jsonify({
        "status": "success",
        "total_users": total_users,
        "active_users": active_users,
        "completed_loops": completed_loops,
        "risk_distribution": risk_distribution,
        "care_track_distribution": care_track_distribution,
        "system_metrics": sys_metrics
    })

@app.route('/')
def index():
    return render_template('dashboard.html', **_dashboard_context())


@app.route('/dashboard', methods=['GET'])
def dashboard():
    return render_template('dashboard.html', **_dashboard_context())


def _dashboard_context():
    metrics = load_metrics()
    total_conversations = metrics.get("total_conversations", 0)
    errors = metrics.get("errors", 0)
    latencies = metrics.get("latencies", [])
    avg_latency = sum(latencies) / len(latencies) if latencies else 0.0
    conv_by_day = metrics.get("conversations_by_day", {})
    days = sorted(conv_by_day.keys())
    counts = [conv_by_day[d] for d in days]
    return {
        "total_conversations": total_conversations,
        "errors": errors,
        "avg_latency": round(avg_latency, 2),
        "days": json.dumps(days),
        "counts": json.dumps(counts),
    }

@app.route('/api/collect_perf', methods=['POST'])
def collect_perf():
    try:
        payload = request.get_json(force=True)
    except Exception:
        payload = None

    if not payload:
        return jsonify({"status": "error", "message": "No payload provided"}), 400

    ts = time.time()
    try:
        with sqlite3.connect(PERF_DB_PATH) as conn:
            c = conn.cursor()
            c.execute('INSERT INTO perf_metrics (ts, remote, payload) VALUES (?, ?, ?)',
                      (ts, request.remote_addr, json.dumps(payload, ensure_ascii=False)))
            conn.commit()
    except Exception as e:
        print(f"⚠️ Failed to persist perf metric to DB: {e}")

    return jsonify({"status": "ok"}), 200

@app.route('/api/perf_summary', methods=['GET'])
def perf_summary():
    try:
        with sqlite3.connect(PERF_DB_PATH) as conn:
            c = conn.cursor()
            c.execute('SELECT payload FROM perf_metrics ORDER BY ts DESC LIMIT 1000')
            rows = c.fetchall()
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

    if not rows:
        return jsonify({"count": 0, "summary": {}})

    metrics = {}
    count = 0
    for (payload_text,) in rows:
        try:
            payload = json.loads(payload_text)
            for k, v in payload.items():
                val = v.get('value') if isinstance(v, dict) else v
                if isinstance(val, (int, float)):
                    metrics.setdefault(k, []).append(float(val))
            count += 1
        except Exception:
            continue

    summary = {
        k: {"count": len(arr), "avg": sum(arr) / len(arr), "min": min(arr), "max": max(arr)}
        for k, arr in metrics.items() if arr
    }
    return jsonify({"count": count, "summary": summary})

@app.route('/export_report', methods=['GET'])
@app.route('/api/export_report', methods=['GET'])
def export_report():
    user_id = request.args.get('user_id')
    if not user_id:
        if USE_FIREBASE and db:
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
            body {{ font-family: 'Sarabun', sans-serif; background-color: #f8fafc; color: #334155; padding: 40px 20px; }}
            .container {{ max-width: 800px; margin: 0 auto; background: white; padding: 40px; border-radius: 12px; box-shadow: 0 4px 6px -1px rgba(0,0,0,0.1); }}
            h1 {{ color: #0284c7; font-size: 28px; margin-bottom: 5px; }}
            .header-meta {{ color: #64748b; margin-bottom: 30px; font-size: 14px; }}
            .section {{ margin-bottom: 30px; border-bottom: 1px solid #e2e8f0; padding-bottom: 20px; }}
            .section-title {{ font-size: 18px; font-weight: 600; color: #1e293b; margin-bottom: 15px; }}
            .grid {{ display: grid; grid-template-columns: repeat(2, 1fr); gap: 20px; }}
            .card {{ background: #f1f5f9; padding: 15px; border-radius: 8px; }}
            .card-label {{ font-size: 12px; color: #64748b; text-transform: uppercase; margin-bottom: 5px; }}
            .card-value {{ font-size: 20px; font-weight: 700; color: #0f172a; }}
            .btn-print {{ background: #0284c7; color: white; border: none; padding: 10px 20px; border-radius: 6px; cursor: pointer; font-weight: 600; margin-bottom: 20px; }}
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
                        <div class="card-label">คะแนน ST-5 Pre (เมินความเครียดก่อนเริ่ม)</div>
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
                    <li>สถานะกิจกรรมพักใจ: <strong>{"สำเร็จแล้ว ✅" if state.get('homework_completed') else "ยังไม่สำเร็จ ❌"}</strong></li>
                </ul>
            </div>
        </div>
    </body>
    </html>
    """
    return render_template_string(html_content)

# =========================================
# 🔔 CRON REMINDER & CALLBACKS API
# =========================================

@app.route('/api/cron_reminder', methods=['POST'])
def cron_reminder():
    user_ids = []
    try:
        with sqlite3.connect(SESSIONS_DB_PATH) as conn:
            c = conn.cursor()
            c.execute("SELECT user_id FROM user_states")
            user_ids = [row[0] for row in c.fetchall()]
    except Exception as e:
        print(f"⚠️ SQLite session retrieval failed for cron: {e}")

    if not user_ids and USE_FIREBASE and db:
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
                state = get_user_state(uid)
                if not state.get("is_registered", False):
                    continue
                    
                nickname = state.get("full_name", "ผู้ใช้งาน")
                if state.get("homework_completed", False) or state.get("day", 0) == 0:
                    state["day"] = state.get("day", 0) + 1
                    state["conversation_turns"] = 0
                    state["tr01_shown"] = False
                    state["tr01_completed"] = False
                    state["homework_shown"] = False
                    state["homework_completed"] = False
                    state["waiting_for_score"] = False
                    state["chatted_days"] = list(set(state.get("chatted_days", []) + [state["day"]]))
                    save_db(uid, state)
                    
                    greeting_text = f"สวัสดีค่ะ อรุณสวัสดิ์ตอนเช้านะคะคุณ{nickname} 🌿 เช้าวันใหม่แล้ว เป็นอย่างไรบ้างคะ วันนี้มีเรื่องอะไรที่อยากมาคุยหรือปรึกษากับปุยใจไหมคะ ปุยใจคอยรับฟังและอยู่ตรงนี้เสมอนะคะ 💛"
                else:
                    greeting_text = f"สวัสดีตอนเช้านะคะคุณ{nickname} 🌿 เมื่อคืนได้นอนหลับฝันดีไหมคะ วันนี้พร้อมกลับมาเริ่มคุยและทำกิจกรรมดูแลใจต่อกับปุยใจหรือยังเอ่ย ปุยใจยังรอคุยอยู่ตรงนี้นะคะ 💛"
                
                # pyrefly: ignore [missing-argument]
                line_bot_api.push_message(PushMessageRequest(to=uid, messages=[TextMessage(text=greeting_text)]))
                pushed_count += 1
            except Exception as pe:
                print(f"⚠️ Failed to push reminder to {uid}: {pe}")
                
    return jsonify({"status": "success", "pushed_count": pushed_count, "total_users": len(user_ids)})

@app.route('/api/register_callback', methods=['GET', 'POST'])
def register_callback():
    if not is_callback_authorized(request):
        return jsonify({"status": "error", "message": "Unauthorized callback"}), 403

    data = {}
    if request.is_json:
        data = request.json or {}
    elif request.form:
        data = request.form.to_dict()
        
    user_id = data.get('user_id') or request.args.get('user_id')
    if not user_id:
        return jsonify({"status": "error", "message": "Missing user_id"}), 400
        
    state = get_user_state(user_id)
    state["is_registered"] = True
    state["faculty"] = data.get('faculty') or request.args.get('faculty') or 'ทั่วไป'
    state["role"] = data.get('role') or request.args.get('role') or 'นักศึกษา'
    state["full_name"] = data.get('full_name') or request.args.get('full_name') or 'ผู้ใช้งานปุยใจ'
    state["intro_consent"] = True
    state["waiting_for_nickname"] = True
    save_db(user_id, state)
    
    if line_bot_api:
        try:
            msg1 = "ลงทะเบียนเสร็จเรียบร้อยแล้วนะคะ ✨"
            w1, w2, w3 = registration_welcome_text()
            # pyrefly: ignore [missing-argument]
            line_bot_api.push_message(PushMessageRequest(
                to=user_id,
                messages=[
                    # pyrefly: ignore [missing-argument]
                    TextMessage(text=msg1),
                    # pyrefly: ignore [missing-argument]
                    TextMessage(text=w1),
                    # pyrefly: ignore [missing-argument]
                    TextMessage(text=w2),
                    # pyrefly: ignore [missing-argument]
                    TextMessage(text=w3)
                ]
            ))
        except Exception as e:
            print(f"⚠️ Failed to push registration confirmation to {user_id}: {e}")
            
    return jsonify({"status": "success", "message": f"User {user_id} registered successfully."})

@app.route('/api/st5_callback', methods=['POST'])
def st5_callback():
    if not is_callback_authorized(request):
        return jsonify({"status": "error", "message": "Unauthorized callback"}), 403

    data = request.json or {}
    user_id = data.get('user_id')
    score_raw = data.get('score')
    if not user_id or score_raw is None:
        return jsonify({"status": "error", "message": "Missing user_id or score"}), 400
        
    score = int(score_raw)
    state = get_user_state(user_id)
    
    test_type = data.get('type') or ('pre' if state.get("st5_pre") is None else 'post')
    
    level = "เครียดน้อย" if score <= 4 else "เครียดปานกลาง" if score <= 7 else "เครียดมาก" if score <= 9 else "เครียดมากที่สุด"
    if score >= 8:
        if state.get("risk_level") != "red":
            state["risk_level"] = "yellow"
    else:
        if state.get("risk_level") not in ["red", "yellow"]:
            state["risk_level"] = "green"
            
    if test_type == 'pre':
        if state.get("st5_pre") is not None:
            return jsonify({"status": "ignored", "message": "ST-5 pre form already completed once."}), 200
        state["st5_pre"] = score
        care_track = classify_stress_care_track(client, state.get("history", []))
        state["care_track"] = care_track
        save_db(user_id, state)
        
        if line_bot_api:
            try:
                results_flex = get_st5_results_flex_message('pre', score, level)
                # pyrefly: ignore [missing-argument]
                line_bot_api.push_message(PushMessageRequest(
                    to=user_id,
                    # pyrefly: ignore [missing-argument, unexpected-keyword]
                    messages=[FlexMessage(alt_text="ผลการประเมิน ST-5 (ก่อนเริ่ม)", contents=FlexContainer.from_dict(results_flex))]
                ))
            except Exception as e:
                print(f"⚠️ Failed to push ST-5 pre results: {e}")
    else:
        if state.get("st5_post") is not None:
            return jsonify({"status": "ignored", "message": "ST-5 post form already completed once."}), 200
        state["st5_post"] = score
        pre_score = state.get("st5_pre", 0)
        post_score = score
        avg_score = (pre_score + post_score) / 2.0
        
        summary_prompt = f"""จากประวัติการสนทนาดูแลใจตลอด 7 วันที่ผ่านมา และคะแนนประเมิน ST-5 (ก่อนเริ่ม: {pre_score} คะแนน, หลังทำกิจกรรม: {post_score} คะแนน, เฉลี่ย: {avg_score} คะแนน)
        ช่วยสรุปผลสัปดาห์ที่ 1 ให้ผู้ใช้ในโทนบวก อบอุ่น และชื่นชมความพยายาม โดยแยกหัวข้อดังนี้ (เขียนอย่างเป็นกันเองและสั้นกระชับ):
        1. คะแนนเฉลี่ยความเครียด
        2. สิ่งที่ผู้ใช้ทำได้ดี (จุดเด่นและความตั้งใจที่พบในประวัติการคุย)
        3. จุดที่ปรับปรุง (แนวทางที่ควรเฝ้าระวังหรือผ่อนคลายเพิ่มเติม)
        4. แนะนำแนวทางดูแลใจต่อสั้นๆ
        """
        
        try:
            summary_contents = consolidate_history(state.get("history", []))
            summary_contents.append({"role": "user", "text": summary_prompt})
            response = generate_content_with_fallback(
                client=client,
                contents=summary_contents,
                instruction="คุณคือบอทปุยใจ สรุปความก้าวหน้ารายสัปดาห์ของผู้ใช้ กระชับและเป็นกันเอง ห้ามยาวเกินไป",
                temperature=0.7
            )
            summary_text = response.text
        except Exception as e:
            print(f"⚠️ Error generating Day 7 summary in callback: {e}")
            summary_text = f"🌿 สรุปความก้าวหน้าสัปดาห์ที่ 1 ของคุณ:\n- คะแนนเฉลี่ย: {avg_score:.1f} คะแนน\n- สิ่งที่ทำได้ดี: คุณมีความตั้งใจในการกลับมาสำรวจใจอย่างสม่ำเสมอค่ะ"
            
        save_db(user_id, state)
        
        if line_bot_api:
            try:
                results_flex = get_st5_results_flex_message('post', score, level)
                # pyrefly: ignore [missing-argument]
                line_bot_api.push_message(PushMessageRequest(
                    to=user_id,
                    # pyrefly: ignore [missing-argument, unexpected-keyword]
                    messages=[FlexMessage(alt_text="ผลการประเมิน ST-5 (หลังกิจกรรม)", contents=FlexContainer.from_dict(results_flex))]
                ))
            except Exception as e:
                print(f"⚠️ Failed to push ST-5 post results: {e}")
                
    return jsonify({"status": "success", "message": "ST5 callback processed."})

@app.route('/api/rq_callback', methods=['POST'])
def rq_callback():
    if not is_callback_authorized(request):
        return jsonify({"status": "error", "message": "Unauthorized callback"}), 403

    data = request.json or {}
    user_id = data.get('user_id')
    if not user_id:
        return jsonify({"status": "error", "message": "Missing user_id"}), 400
        
    state = get_user_state(user_id)
    if state.get("rq_completed", False):
        return jsonify({"status": "ignored", "message": "RQ form already completed once."}), 200
        
    state["rq_completed"] = True
    save_db(user_id, state)
    
    if line_bot_api:
        try:
            # pyrefly: ignore [missing-argument]
            line_bot_api.push_message(PushMessageRequest(
                to=user_id,
                # pyrefly: ignore [missing-argument]
                messages=[TextMessage(text="ขอบคุณจากใจเลยน้าที่สละเวลาและเปิดโอกาสให้ตัวเองได้สำรวจหัวใจผ่านแบบประเมิน 🌿💛 ปุยใจบันทึกเรียบร้อยแล้วนะคะ คุณเก่งและอ่อนโยนกับตัวเองมากๆ เลยน้า ✨")]
            ))
        except Exception as e:
            print(f"⚠️ Failed to push RQ confirmation: {e}")
            
    return jsonify({"status": "success", "message": "RQ callback processed."})

@app.route('/api/feedback_callback', methods=['POST'])
def feedback_callback():
    if not is_callback_authorized(request):
        return jsonify({"status": "error", "message": "Unauthorized callback"}), 403

    data = request.json or {}
    user_id = data.get('user_id')
    if not user_id:
        return jsonify({"status": "error", "message": "Missing user_id"}), 400
        
    state = get_user_state(user_id)
    state["feedback_completed"] = True
    save_db(user_id, state)
    
    if line_bot_api:
        try:
            # pyrefly: ignore [missing-argument]
            line_bot_api.push_message(PushMessageRequest(
                to=user_id,
                # pyrefly: ignore [missing-argument]
                messages=[TextMessage(text="ขอบคุณมากๆ เลยนะคะสำหรับแบบประเมินความพึงพอใจ 🌿💛 ปุยใจจะนำทุกข้อเสนอแนะไปพัฒนาให้ดียิ่งขึ้นน้า ✨")]
            ))
        except Exception as e:
            print(f"⚠️ Failed to push Feedback confirmation: {e}")
            
    return jsonify({"status": "success", "message": "Feedback callback processed."})

# =========================================
# 🚨 API สำหรับระบบ TAKEOVER (นักจิตวิทยาคุยแทน AI)
# =========================================

@app.route('/api/takeover/list', methods=['GET'])
def takeover_list():
    if not is_admin_authorized(request):
        return jsonify({"status": "error", "message": "Unauthorized admin access"}), 403

    try:
        all_states = session_store.list_all()
    except Exception as e:
        print(f"⚠️ Error listing sessions: {e}")
        all_states = user_states
        
    users = []
    for uid, state in all_states.items():
        if state.get("is_suicidal") or state.get("claimed_by"):
            users.append({
                "user_id": uid,
                "full_name": state.get("full_name") or f"ผู้ใช้ ({uid[:5]})",
                "day": state.get("day", 0),
                "care_track": state.get("care_track") or "ไม่ระบุ",
                "claimed_by": state.get("claimed_by"),
                "is_suicidal": state.get("is_suicidal", False),
                "role": state.get("role", "นักศึกษา"),
                "faculty": state.get("faculty", "ทั่วไป"),
                "risk_level": state.get("risk_level", "green"),
                "primary_stressor": state.get("primary_stressor") or "เรียนไม่ไหว",
                "state_feeling": state.get("state_feeling") or "Burnout",
                "coping_strategy": state.get("coping_strategy") or "ใจดีกับตัวเอง"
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
    text = data.get('text')
    if not user_id or not text:
        return jsonify({"status": "error", "message": "Missing user_id or text"}), 400
        
    state = get_user_state(user_id)
    state.setdefault("history", []).append({"role": "model", "text": f"[นักจิตวิทยาคลินิก]: {text}"})
    save_db(user_id, state)
    
    if line_bot_api:
        try:
            # pyrefly: ignore [missing-argument]
            line_bot_api.push_message(PushMessageRequest(
                to=user_id,
                # pyrefly: ignore [missing-argument]
                messages=[TextMessage(text=text)]
            ))
        except Exception as e:
            return jsonify({"status": "error", "message": f"LINE error: {str(e)}"}), 500
            
    return jsonify({"status": "success"})

@app.route('/api/takeover/release', methods=['GET', 'POST'])
def release_takeover():
    user_id = request.args.get('user_id') or (request.json or {}).get('user_id')
    if user_id:
        state = get_user_state(user_id)
        state["claimed_by"] = None
        state["is_suicidal"] = False
        state["risk_level"] = "green"
        save_db(user_id, state)
        return jsonify({"status": "success", "message": f"Released takeover for user {user_id}. AI control restored."})
    
    try:
        all_states = session_store.list_all()
    except Exception:
        all_states = user_states
        
    released = []
    for uid, d in all_states.items():
        if d.get("claimed_by"):
            d["claimed_by"] = None
            d["is_suicidal"] = False
            d["risk_level"] = "green"
            save_db(uid, d)
            released.append(uid)
            
    return jsonify({"status": "success", "message": f"Released takeover for users: {released}"})

# =========================================
# 💬 WEB CHAT TEST API (ทดสอบบนเบราว์เซอร์)
# =========================================

@app.route('/chat', methods=['POST'])
def chat_api():
    import random
    data = request.json or {}
    user_text = data.get('text', '')
    history = data.get('history', [])
    state = {
        "day": data.get('day', 0),
        "intro_consent": data.get('intro_consent', False),
        "conversation_turns": data.get('conversation_turns', 0) + 1,
        "tr01_shown": data.get('tr01_shown', False)
    }

    instruction = get_puijai_instruction(state["day"], state["intro_consent"], state["conversation_turns"])
    history.append({"role": "user", "parts": [{"text": user_text}]})
    formatted_history = consolidate_history(history)

    fallback_options = [
        "ฟังเรื่องที่คุณเล่าแล้วปุยใจจุกและเจ็บแทนในอกเลยน้า 💛 ขอบคุณที่ไว้ใจระบายให้ฟัง ปุยใจคอยอยู่เคียงข้างและโอบอุ้มคุณตรงนี้เสมอนะคะ ✨",
        "สัมผัสได้เลยว่าเรื่องนี้มันตึง หนักหนา และจุกในใจมากๆ 🌿 พักใจสักแป๊บน้า ปุยใจพร้อมรับฟังและอยู่ข้างๆ คุณเสมอค่ะ ✨",
        "โอบกอดแน่นๆ น้านาย 💛 เรื่องที่เจอมาคงทำให้ล้าและนอยด์มากๆ เลยใช่ไหมเอ่ย ปุยใจพร้อมอยู่เป็นเพื่อนเคียงข้างและรับฟังคุณเสมอนะคะ ✨"
    ]

    try:
        response = generate_content_with_fallback(
            client=client,
            contents=formatted_history,
            instruction=instruction,
            temperature=0.85
        )
        reply_text = getattr(response, 'text', None) or random.choice(fallback_options)
        history.append({"role": "model", "parts": [{"text": reply_text}]})
        state["history"] = history
        return jsonify({"status": "success", "reply": reply_text, "new_state": state, "history": history})
    except Exception as e:
        print(f"⚠️ Chat API error: {e}")
        fallback_reply = random.choice(fallback_options)
        history.append({"role": "model", "parts": [{"text": fallback_reply}]})
        state["history"] = history
        return jsonify({"status": "success", "reply": fallback_reply, "new_state": state, "history": history})

# =========================================
# 📓 NOTEBOOKLM INTEGRATION ENDPOINTS
# =========================================

@app.route("/notebook")
@app.route("/notebook/")
def serve_notebook_ui():
    return send_from_directory(STATIC_NOTEBOOK_DIR, "index.html")

@app.route("/notebook/<path:filename>")
def serve_notebook_static(filename):
    return send_from_directory(STATIC_NOTEBOOK_DIR, filename)

@app.route("/api/notebook/sources", methods=["GET"])
def get_notebook_sources():
    sources_list = [
        {
            "id": info["id"],
            "title": info["title"],
            "type": info["type"],
            "word_count": info["word_count"],
            "chunk_count": info["chunk_count"],
            "created_at": info["created_at"]
        }
        for info in ns.NOTEBOOK_STORAGE["sources"].values()
    ]
    return jsonify({"status": "success", "total_sources": len(sources_list), "sources": sources_list})

@app.route("/api/notebook/upload", methods=["POST"])
def upload_notebook_file():
    if "file" not in request.files:
        return jsonify({"status": "error", "message": "No file part in request"}), 400
    file = request.files["file"]
    if file.filename == "":
        return jsonify({"status": "error", "message": "No file selected"}), 400
    # pyrefly: ignore [missing-attribute]
    # pyrefly: ignore [missing-attribute]
    source_info = ns.process_file_upload(file.filename, file.read())
    return jsonify({"status": "success", "message": f"Uploaded {file.filename}", "source": source_info})

@app.route("/api/notebook/add-url", methods=["POST"])
def add_notebook_url():
    data = request.get_json() or {}
    url = data.get("url", "").strip()
    if not url:
        return jsonify({"status": "error", "message": "URL is required"}), 400
    # pyrefly: ignore [missing-attribute]
    source_info = ns.process_url_source(url)
    return jsonify({"status": "success", "message": f"Ingested {url}", "source": source_info})

@app.route("/api/notebook/sources/<source_id>", methods=["DELETE"])
def delete_notebook_source(source_id):
    if source_id in ns.NOTEBOOK_STORAGE["sources"]:
        del ns.NOTEBOOK_STORAGE["sources"][source_id]
        return jsonify({"status": "success", "message": "Deleted"})
    return jsonify({"status": "error", "message": "Not found"}), 404

@app.route("/api/notebook/chat", methods=["POST"])
def notebook_chat():
    data = request.get_json(silent=True) or {}
    question = (data.get("message") or data.get("question") or data.get("text") or data.get("prompt") or "").strip()
    active_sources = data.get("active_sources", None)
    if not question:
        return jsonify({"status": "error", "message": "Question prompt is required"}), 400
    try:
        chat_result = ns.answer_grounded_question(question, active_source_ids=active_sources)
        return jsonify({
            "status": "success", 
            "answer": chat_result.get("answer", ""), 
            "citations": chat_result.get("citations", [])
        })
    except Exception as e:
        print(f"⚠️ Error in notebook_chat API: {e}")
        return jsonify({"status": "error", "message": f"Server error: {str(e)}"}), 500


@app.route("/api/notebook/generate-artifact", methods=["POST"])
def generate_notebook_artifact():
    data = request.get_json() or {}
    artifact_type = data.get("type", "study_guide")
    active_sources = data.get("active_sources", None)
    content = ns.generate_studio_artifact(artifact_type, active_source_ids=active_sources)
    return jsonify({"status": "success", "type": artifact_type, "content": content})

@app.route("/api/notebook/generate-podcast", methods=["POST"])
def generate_notebook_podcast():
    data = request.get_json() or {}
    active_sources = data.get("active_sources", None)
    podcast_data = ns.generate_podcast_overview(active_source_ids=active_sources)
    return jsonify({"status": "success", "podcast": podcast_data})

@app.route("/api/notebook/notes", methods=["GET", "POST"])
def manage_notebook_notes():
    if request.method == "GET":
        return jsonify({"status": "success", "notes": list(ns.NOTEBOOK_STORAGE["notes"].values())})
    data = request.get_json() or {}
    title = data.get("title", "Untitled Note").strip()
    content = data.get("content", "").strip()
    note_id = f"note_{time.time_ns()}"
    note_obj = {"id": note_id, "title": title, "content": content, "created_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    ns.NOTEBOOK_STORAGE["notes"][note_id] = note_obj
    return jsonify({"status": "success", "note": note_obj})

@app.route("/api/notebook/notes/<note_id>", methods=["DELETE"])
def delete_notebook_note(note_id):
    if note_id in ns.NOTEBOOK_STORAGE["notes"]:
        del ns.NOTEBOOK_STORAGE["notes"][note_id]
        return jsonify({"status": "success", "message": "Note deleted"})
    return jsonify({"status": "error", "message": "Not found"}), 404

# =========================================
# 🟢 WEBHOOK สำหรับ LINE OA
# =========================================

@app.route("/webhook", methods=['POST'])
def callback():
    signature = request.headers.get('X-Line-Signature')
    body = request.get_data(as_text=True)
    if not signature and os.getenv('LINE_CHANNEL_SECRET'):
        return jsonify({"status": "error", "message": "Missing X-Line-Signature header"}), 400
    try: 
        handler.handle(body, signature)
    except InvalidSignatureError:
        print("🚨 [Security Alert] Invalid LINE Signature detected! Rejecting request.")
        return jsonify({"status": "error", "message": "Invalid signature"}), 400
    except Exception as e:
        print(f"⚠️ Webhook processing warning: {e}")
        return 'OK', 200
    return 'OK'

if __name__ == '__main__':
    port = int(os.getenv("PORT", 5000))
    print(f"🚀 Puijai Server & NotebookLM Web App running on http://127.0.0.1:{port}")
    app.run(host="0.0.0.0", port=port, debug=True)