import json
# pyrefly: ignore [missing-import]
from linebot.v3.messaging import FlexMessage, FlexContainer

trigger_keywords = ["กิจกรรม", "การบ้าน", "ชวน", "ลอง"]

daily_tasks = {
    1: {"task": "ลองอบกอดตัวเองและฝึกสร้างนิสัยรักตัวเอง พร้อมเข้าใจความเป็นคุณ"},
    2: {"task": "ฝึกมีสติ 3 นาที"},
    3: {"task": "Golden Circle"},
    4: {"task": "Wounded Story Tellers"},
    5: {"task": "เด็กน้อยในใจ"},
    6: {"task": "Random act of Kindness"},
    7: {"task": "Gratitude Letter"},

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
                { "type": "text", "text": f"✨ กิจกรรมพักใจ (Day {day})", "weight": "bold", "color": "#be123c", "size": "lg" }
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
                        { "type": "text", "text": "📖 ชวนทำกิจกรรมพักใจ", "weight": "bold", "size": "sm", "color": "#1e293b" },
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
                    "action": { 
                        "type": "postback", 
                        "label": "ขอบคุณนะ 🌿", 
                        "data": json.dumps({"button_id": f"hw_done_{turn}", "text": "ขอบคุณนะค่ะ 🌿"}),
                        "displayText": "ขอบคุณนะค่ะ 🌿" 
                    }, 
                    "style": "primary", 
                    "color": "#db2777"
                }
            ], 
            "paddingAll": "16px" 
        }
    }
    
    # pyrefly: ignore [missing-argument]
    return FlexMessage(
        # pyrefly: ignore [unexpected-keyword]
        alt_text="กิจกรรมพักใจ",
        contents=FlexContainer.from_dict(flex_content)
    )
