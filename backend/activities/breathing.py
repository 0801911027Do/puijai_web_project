import json
import os
# pyrefly: ignore [missing-import]
from linebot.v3.messaging import FlexMessage, FlexContainer

trigger_keywords = ["สูดหายใจ", "หน้าอก", "ประโยค", "ในหัว", "หายใจ"]

def check_trigger(bot_reply, state, user_text):
    text_lower = (user_text or "").lower().strip()
    if any(cmd in text_lower for cmd in ["/breathing", "/relax", "/พักใจ", "/พักประโยค", "/หายใจ", "พักจากประโยคในหัว", "ขอฝึกหายใจ", "ขอฝึกสติ", "ฝึกหายใจ"]):
        return True
    return not state.get("tr01_shown", False) and state.get("conversation_turns", 0) >= 4

def generate_message(state, user_text, score=None):
    turn = state.get("conversation_turns", 0)
    liff_url = os.getenv("LIFF_MEDITATION_URL", "https://puijai-meditation.vercel.app")
    subtitle = "ให้ใจมีพื้นที่สงบขึ้นเล็กน้อย"
    if score is not None:
        emoji = "🍃" if score <= 3 else "🌿" if score <= 7 else "🌸"
        msg = "สูดลมหายใจเพื่อเติมความสดชื่นเบาๆ นะคะ" if score <= 3 else "พักจากเรื่องคิดสับสน แล้วดึงใจกลับมาที่กายค่ะ" if score <= 7 else "ค่อยๆ วางใจลง สูดลมหายใจอย่างอ่อนโยนที่สุดนะคะ"
        subtitle = f"คะแนนความหนัก {score}/10: {msg} {emoji}"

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
                { "type": "text", "text": f"{i}️⃣ {desc}", "size": "sm", "color": "#334155", "margin": "md" }
                for i, desc in (("1", "ลองหลับตาลงช้าๆ"), ("2", "วางมือสัมผัสที่หน้าอกเบาๆ"), ("3", "สูดลมหายใจลึกๆ 3 ครั้ง"))
            ], 
            "paddingAll": "20px" 
        },
        "footer": { 
            "type": "box", 
            "layout": "vertical", 
            "spacing": "sm", 
            "contents": [
                {
                    "type": "button",
                    "action": { "type": "uri", "label": "🎈 เปิดวิดีโอนำลมหายใจและเสียงสมาธิ", "uri": liff_url },
                    "style": "link",
                    "color": "#0284c7",
                    "height": "sm"
                },
                { 
                    "type": "button", 
                    "action": { 
                        "type": "postback", 
                        "label": "✅ ทำเสร็จแล้ว 🌿", 
                        "data": json.dumps({"button_id": "confirm_breathing", "text": "ทำเสร็จแล้ว 🌿"}),
                        "displayText": "ทำเสร็จแล้ว 🌿" 
                    }, 
                    "style": "primary", 
                    "color": "#0284c7" 
                }
            ], 
            "paddingAll": "16px" 
        }
    }
    
    # pyrefly: ignore [missing-argument]
    return FlexMessage(
        # pyrefly: ignore [unexpected-keyword]
        alt_text="แบบฝึกหัดสูดหายใจ 🌿",
        contents=FlexContainer.from_dict(flex_content)
    )
