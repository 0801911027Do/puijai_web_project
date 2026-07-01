from linebot.v3.messaging import FlexMessage, FlexContainer

trigger_keywords = ["กิจกรรม", "การบ้าน", "ชวน", "ก่อนนอน", "ลอง"]

daily_tasks = {
    1: {"task": "3 สิ่งที่ดีในชีวิต"},
    2: {"task": "ฝึกมีสติ 3 นาที"},
    3: {"task": "Golden Circle"},
    4: {"task": "Wounded Story Tellers"},
    5: {"task": "เด็กน้อยในใจ"},
    6: {"task": "Random act of Kindness"},
    7: {"task": "Gratitude Letter"}
}

def check_trigger(bot_reply, state, user_text):
    day = state.get("day", 1)
    turns = state.get("conversation_turns", 0)
    # Check if homework was already shown in this conversation turn session
    if state.get("homework_shown", False):
        return False
    if day == 7:
        return True
    if turns >= 5 and any(kw in bot_reply for kw in trigger_keywords):
        return True
    return False

def generate_message(state, user_text, bot_reply=None):
    turn = state.get("conversation_turns", 0)
    day = state.get("day", 1)
    task_data = daily_tasks.get(day, {"task": "-"})
    
    flex_content = {
        "type": "bubble", 
        "size": "mega",
        "header": { 
            "type": "box", 
            "layout": "vertical", 
            "contents": [
                { "type": "text", "text": f"🌙 กิจกรรมก่อนนอน (Day {day})", "weight": "bold", "color": "#be123c", "size": "lg" }
            ], 
            "backgroundColor": "#fff1f2", 
            "paddingAll": "16px" 
        },
        "body": { 
            "type": "box", 
            "layout": "vertical", 
            "spacing": "md", 
            "contents": [
                { 
                    "type": "box", 
                    "layout": "vertical", 
                    "contents": [
                        { "type": "text", "text": "📖 ชวนทำก่อนนอน", "weight": "bold", "size": "sm", "color": "#1e293b" },
                        { "type": "text", "text": task_data['task'], "size": "xs", "color": "#475569", "wrap": True, "margin": "xs" }
                    ]
                }
            ], 
            "paddingAll": "20px" 
        },
        "footer": { 
            "type": "box", 
            "layout": "vertical", 
            "spacing": "md", 
            "contents": [
                {
                    "type": "button", 
                    "action": { "type": "message", "label": "ขอบคุณนะ 🌿", "text": f"ขอบคุณนะ ฝันดีครับ/ค่ะ 🌿 [ID: hw_done_{turn}]" }, 
                    "style": "primary", 
                    "color": "#db2777"
                },
                {
                    "type": "separator",
                    "margin": "md"
                },
                {
                    "type": "box",
                    "layout": "horizontal",
                    "spacing": "sm",
                    "contents": [
                        { "type": "text", "text": "คุณรู้สึกอย่างไรกับแบบฝึกหัดนี้?", "size": "xs", "color": "#64748b", "align": "center" }
                    ],
                    "margin": "sm"
                },
                {
                    "type": "box",
                    "layout": "horizontal",
                    "spacing": "md",
                    "contents": [
                        { "type": "button", "action": { "type": "message", "label": "👍 ดี", "text": f"[ระบบ: Feedback 👍 ดี] [ID: hw_feed_{turn}]" }, "style": "secondary", "color": "#db2777", "size": "sm" },
                        { "type": "button", "action": { "type": "message", "label": "👎 ไม่โอเค", "text": f"[ระบบ: Feedback 👎 ไม่โอเค] [ID: hw_feed_{turn}]" }, "style": "secondary", "color": "#ef4444", "size": "sm" }
                    ]
                }
            ], 
            "paddingAll": "16px" 
        }
    }
    
    return FlexMessage(
        alt_text="กิจกรรมก่อนนอน",
        contents=FlexContainer.from_dict(flex_content)
    )
