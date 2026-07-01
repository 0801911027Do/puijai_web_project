from linebot.v3.messaging import FlexMessage, FlexContainer

trigger_keywords = ["สูดหายใจ", "หน้าอก", "ประโยค", "ในหัว", "หายใจ"]

def check_trigger(bot_reply, state, user_text):
    return not state.get("tr01_shown", False) and state.get("conversation_turns", 0) >= 4

def generate_message(state, user_text, score=None):
    turn = state.get("conversation_turns", 0)
    subtitle = "ให้ใจมีพื้นที่สงบขึ้นเล็กน้อย"
    if score is not None:
        if 1 <= score <= 3:
            subtitle = f"คะแนนความหนัก {score}/10: สูดลมหายใจเพื่อเติมความสดชื่นเบาๆ นะคะ 🍃"
        elif 4 <= score <= 7:
            subtitle = f"คะแนนความหนัก {score}/10: พักจากเรื่องคิดสับสน แล้วดึงใจกลับมาที่กายค่ะ 🌿"
        elif 8 <= score <= 10:
            subtitle = f"คะแนนความหนัก {score}/10: ค่อยๆ วางใจลง สูดลมหายใจอย่างอ่อนโยนที่สุดนะคะ 🌸"

    flex_content = {
        "type": "bubble", 
        "size": "mega",
        "header": { 
            "type": "box", 
            "layout": "vertical", 
            "contents": [
                { "type": "text", "text": "🍃 พักจากประโยคในหัว", "weight": "bold", "color": "#0369a1", "size": "lg" },
                { "type": "text", "text": subtitle, "size": "xs", "color": "#0e7490" if score else "#64748b", "margin": "sm", "wrap": True }
            ], 
            "backgroundColor": "#f0f9ff", 
            "paddingAll": "16px" 
        },
        "body": { 
            "type": "box", 
            "layout": "vertical", 
            "contents": [
                { "type": "text", "text": "1️⃣ ลองหลับตาลงช้าๆ", "size": "sm", "color": "#334155", "margin": "md" },
                { "type": "text", "text": "2️⃣ วางมือสัมผัสที่หน้าอกเบาๆ", "size": "sm", "color": "#334155", "margin": "md" },
                { "type": "text", "text": "3️⃣ สูดลมหายใจลึกๆ 3 ครั้ง", "size": "sm", "color": "#334155", "margin": "md" }
            ], 
            "paddingAll": "20px" 
        },
        "footer": { 
            "type": "box", 
            "layout": "vertical", 
            "spacing": "md", 
            "contents": [
                {
                    "type": "box",
                    "layout": "horizontal",
                    "spacing": "sm",
                    "contents": [
                        { "type": "button", "action": { "type": "message", "label": "✅ ทำเสร็จแล้วครับ", "text": f"ทำเสร็จแล้วครับ 🌿 [ID: breathe_done_{turn}]" }, "style": "primary", "color": "#0284c7" },
                        { "type": "button", "action": { "type": "message", "label": "✅ ทำเสร็จแล้วค่ะ", "text": f"ทำเสร็จแล้วค่ะ 🌿 [ID: breathe_done_{turn}]" }, "style": "primary", "color": "#0284c7" }
                    ]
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
                        { "type": "button", "action": { "type": "message", "label": "👍 ดี", "text": f"[ระบบ: Feedback 👍 ดี] [ID: breathe_feed_{turn}]" }, "style": "secondary", "color": "#0284c7", "size": "sm" },
                        { "type": "button", "action": { "type": "message", "label": "👎 ไม่โอเค", "text": f"[ระบบ: Feedback 👎 ไม่โอเค] [ID: breathe_feed_{turn}]" }, "style": "secondary", "color": "#ef4444", "size": "sm" }
                    ]
                }
            ], 
            "paddingAll": "16px" 
        }
    }
    
    return FlexMessage(
        alt_text="แบบฝึกหัดสูดหายใจ 🌿",
        contents=FlexContainer.from_dict(flex_content)
    )
