import json
from linebot.v3.messaging import FlexMessage, FlexContainer

trigger_keywords = ["กิจกรรม", "การบ้าน", "ชวน", "ก่อนนอน", "ลอง"]

daily_tasks = {
    1: {"task": "3 สิ่งที่ดีในชีวิต"},
    2: {"task": "ฝึกมีสติ 3 นาที"},
    3: {"task": "Golden Circle"},
    4: {"task": "Wounded Story Tellers"},
    5: {"task": "เด็กน้อยในใจ"},
    6: {"task": "Random act of Kindness"},
    7: {"task": "Gratitude Letter"},
    8: {"task": "ทำความเข้าใจความรู้สึกตัวเอง"},
    9: {"task": "สำรวจพลังกายพลังใจ"},
    10: {"task": "ฝึกการยอมรับสิ่งที่เป็นอยู่"},
    11: {"task": "ทบทวนข้อดีของตัวเอง"},
    12: {"task": "ฝึกจัดการความคิดลบที่แวบเข้ามา"},
    13: {"task": "ฝึกมองหาสิ่งดีๆ รอบตัว"},
    14: {"task": "ฝึกเทคนิคจัดการเวลาและภาระงาน"},
    15: {"task": "ประเมินสุขภาพใจรอบครึ่งเดือน"},
    16: {"task": "สำรวจเป้าหมายและสิ่งสำคัญในชีวิต"},
    17: {"task": "ทบทวนความสัมพันธ์และคนรอบข้าง"},
    18: {"task": "ฝึกการสื่อสารอย่างจริงใจและสร้างสรรค์"},
    19: {"task": "สำรวจความเครียดสะสมและวิธีผ่อนคลาย"},
    20: {"task": "ฝึกทบทวนการเรียนรู้และเติบโต"},
    21: {"task": "ฝึกสร้างนิสัยความรักในตัวเอง (Self-Love)"},
    22: {"task": "สำรวจสิ่งยึดเหนี่ยวจิตใจของตัวเอง"},
    23: {"task": "ฝึกสร้างนิสัยเปิดใจคุยเรื่องลำบาก"},
    24: {"task": "ทบทวนและตกตะกอนเทคนิคที่เรียนรู้มา"},
    25: {"task": "ฝึกความเห็นอกเห็นใจผู้อื่น (Empathy)"},
    26: {"task": "สำรวจแรงบันดาลใจและพลังขับเคลื่อนชีวิต"},
    27: {"task": "ฝึกคิดเชิงบวกแบบยืดหยุ่น"},
    28: {"task": "ฝึกขอบคุณสิ่งรอบตัวในมุมใหม่ๆ"},
    29: {"task": "ทบทวนและสร้างความยั่งยืนให้ใจ"},
    30: {"task": "ประเมินสุขภาพใจเมื่อครบ 30 วัน"},
    31: {"task": "สรุปการเดินทางร่วมกันตลอด 31 วัน"}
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
                    "action": { 
                        "type": "postback", 
                        "label": "ขอบคุณนะ 🌿", 
                        "data": json.dumps({"button_id": f"hw_done_{turn}", "text": "ขอบคุณนะ ฝันดีครับ/ค่ะ 🌿"}),
                        "displayText": "ขอบคุณนะ ฝันดีครับ/ค่ะ 🌿" 
                    }, 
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
                        { 
                            "type": "button", 
                            "action": { 
                                "type": "postback", 
                                "label": "👍 ดี", 
                                "data": json.dumps({"button_id": f"hw_feed_{turn}", "text": "[ระบบ: Feedback 👍 ดี]"}),
                                "displayText": "[ระบบ: Feedback 👍 ดี]" 
                            }, 
                            "style": "secondary", 
                            "color": "#db2777", 
                            "size": "sm" 
                        },
                        { 
                            "type": "button", 
                            "action": { 
                                "type": "postback", 
                                "label": "👎 ไม่โอเค", 
                                "data": json.dumps({"button_id": f"hw_feed_{turn}", "text": "[ระบบ: Feedback 👎 ไม่โอเค]"}),
                                "displayText": "[ระบบ: Feedback 👎 ไม่โอเค]" 
                            }, 
                            "style": "secondary", 
                            "color": "#ef4444", 
                            "size": "sm" 
                        }
                    ]
                }
            ], 
            "paddingAll": "16px" 
        }
    }
    
    # pyrefly: ignore [missing-argument]
    return FlexMessage(
        # pyrefly: ignore [unexpected-keyword]
        alt_text="กิจกรรมก่อนนอน",
        contents=FlexContainer.from_dict(flex_content)
    )
