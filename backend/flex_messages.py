import json

PRIMARY_BG = "#f4f9ff"
PRIMARY_SURFACE = "#f8fbff"
PRIMARY_SOFT = "#dbeafe"
PRIMARY_ACCENT = "#2563eb"
PRIMARY_ACCENT_DARK = "#1d4ed8"
PRIMARY_TEXT = "#0f172a"
SECONDARY_TEXT = "#475569"
MUTED_TEXT = "#64748b"


def get_breathing_flex_message(score=None):
    subtitle = "ให้ใจมีพื้นที่สงบและผ่อนคลายจากความคิดที่สับสน"
    score_badge_bg = "#e0f2fe"
    score_badge_color = PRIMARY_ACCENT
    score_text = "ผ่อนคลายใจ"

    if score is not None:
        if 1 <= score <= 3:
            subtitle = f"คะแนนความหนัก {score}/10: สูดลมหายใจเพื่อเติมความสดชื่นเบาๆ นะคะ 🍃"
            score_badge_bg = "#dcfce7"
            score_badge_color = "#15803d"
            score_text = f"ระดับ 1-3 : ผ่อนคลายเบาๆ ({score}/10)"
        elif 4 <= score <= 7:
            subtitle = f"คะแนนความหนัก {score}/10: พักจากเรื่องคิดสับสน แล้วดึงใจกลับมาที่กายค่ะ 🌿"
            score_badge_bg = "#fef3c7"
            score_badge_color = "#b45309"
            score_text = f"ระดับ 4-7 : ปานกลาง ({score}/10)"
        elif 8 <= score <= 10:
            subtitle = f"คะแนนความหนัก {score}/10: ค่อยๆ วางใจลง สูดลมหายใจอย่างอ่อนโยนที่สุดนะคะ 🌸"
            score_badge_bg = "#ffe4e6"
            score_badge_color = "#be123c"
            score_text = f"ระดับ 8-10 : ตึงเครียดมาก ({score}/10)"

    body_contents = []
    if score is not None:
        body_contents.append({
            "type": "box",
            "layout": "horizontal",
            "contents": [
                {
                    "type": "text",
                    "text": f"📊 {score_text}",
                    "size": "xs",
                    "color": score_badge_color,
                    "weight": "bold",
                    "flex": 0
                }
            ],
            "backgroundColor": score_badge_bg,
            "cornerRadius": "lg",
            "paddingAll": "6px",
            "paddingStart": "12px",
            "paddingEnd": "12px"
        })

    body_contents.extend([
        {
            "type": "box",
            "layout": "horizontal",
            "spacing": "md",
            "contents": [
                {
                    "type": "box",
                    "layout": "vertical",
                    # pyrefly: ignore [bad-assignment]
                    "contents": [
                        {
                            "type": "text",
                            "text": "1",
                            "size": "sm",
                            "color": PRIMARY_ACCENT,
                            "weight": "bold",
                            "align": "center"
                        }
                    ],
                    "backgroundColor": PRIMARY_SOFT,
                    "cornerRadius": "100px",
                    "width": "28px",
                    "height": "28px",
                    "justifyContent": "center",
                    "alignItems": "center"
                },
                {
                    "type": "box",
                    "layout": "vertical",
                    # pyrefly: ignore [bad-assignment]
                    "contents": [
                        {
                            "type": "text",
                            "text": "ผ่อนคลายสายตา 👁️",
                            "weight": "bold",
                            "size": "sm",
                            "color": PRIMARY_TEXT
                        },
                        {
                            "type": "text",
                            "text": "ลองค่อยๆ ปิดตาลงช้าๆ หรือทอดสายตามองต่ำผ่อนคลาย",
                            "size": "xs",
                            "color": MUTED_TEXT,
                            "wrap": True,
                            "margin": "xs"
                        }
                    ]
                }
            ],
            "backgroundColor": "#f8fafc",
            "cornerRadius": "md",
            "paddingAll": "12px"
        },
        {
            "type": "box",
            "layout": "horizontal",
            "spacing": "md",
            "contents": [
                {
                    "type": "box",
                    "layout": "vertical",
                    # pyrefly: ignore [bad-assignment]
                    "contents": [
                        {
                            "type": "text",
                            "text": "2",
                            "size": "sm",
                            "color": PRIMARY_ACCENT,
                            "weight": "bold",
                            "align": "center"
                        }
                    ],
                    "backgroundColor": PRIMARY_SOFT,
                    "cornerRadius": "100px",
                    "width": "28px",
                    "height": "28px",
                    "justifyContent": "center",
                    "alignItems": "center"
                },
                {
                    "type": "box",
                    "layout": "vertical",
                    # pyrefly: ignore [bad-assignment]
                    "contents": [
                        {
                            "type": "text",
                            "text": "รับรู้สัมผัส ✋",
                            "weight": "bold",
                            "size": "sm",
                            "color": PRIMARY_TEXT
                        },
                        {
                            "type": "text",
                            "text": "วางมือสัมผัสเบาๆ ที่หน้าอกหรือหน้าท้อง สัมผัสถึงการเคลื่อนไหว",
                            "size": "xs",
                            "color": MUTED_TEXT,
                            "wrap": True,
                            "margin": "xs"
                        }
                    ]
                }
            ],
            "backgroundColor": "#f8fafc",
            "cornerRadius": "md",
            "paddingAll": "12px"
        },
        {
            "type": "box",
            "layout": "horizontal",
            "spacing": "md",
            "contents": [
                {
                    "type": "box",
                    "layout": "vertical",
                    # pyrefly: ignore [bad-assignment]
                    "contents": [
                        {
                            "type": "text",
                            "text": "3",
                            "size": "sm",
                            "color": PRIMARY_ACCENT,
                            "weight": "bold",
                            "align": "center"
                        }
                    ],
                    "backgroundColor": PRIMARY_SOFT,
                    "cornerRadius": "100px",
                    "width": "28px",
                    "height": "28px",
                    "justifyContent": "center",
                    "alignItems": "center"
                },
                {
                    "type": "box",
                    "layout": "vertical",
                    # pyrefly: ignore [bad-assignment]
                    "contents": [
                        {
                            "type": "text",
                            "text": "หายใจลึกๆ 3 ครั้ง 🌬️",
                            "weight": "bold",
                            "size": "sm",
                            "color": PRIMARY_TEXT
                        },
                        {
                            "type": "text",
                            "text": "สูดลมหายใจเข้าลึกๆ... ค่อยๆ ผ่อนลมหายใจออกช้าๆ ให้ใจเบาลง",
                            "size": "xs",
                            "color": MUTED_TEXT,
                            "wrap": True,
                            "margin": "xs"
                        }
                    ]
                }
            ],
            "backgroundColor": "#f8fafc",
            "cornerRadius": "md",
            "paddingAll": "12px"
        }
    ])

    return {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "contents": [
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {
                            "type": "box",
                            "layout": "vertical",
                            "contents": [
                                {
                                    "type": "text",
                                    "text": "🧘 MINDFUL BREATHING",
                                    "size": "xxs",
                                    "color": PRIMARY_ACCENT,
                                    "weight": "bold"
                                }
                            ],
                            "backgroundColor": PRIMARY_SOFT,
                            "cornerRadius": "md",
                            "paddingAll": "4px",
                            "paddingStart": "8px",
                            "paddingEnd": "8px"
                        }
                    ]
                },
                {
                    "type": "text",
                    "text": "🍃 พักจากประโยคในหัว",
                    "weight": "bold",
                    "color": PRIMARY_ACCENT_DARK,
                    "size": "xl",
                    "margin": "md"
                },
                {
                    "type": "text",
                    "text": subtitle,
                    "size": "xs",
                    "color": SECONDARY_TEXT,
                    "margin": "sm",
                    "wrap": True
                }
            ],
            "backgroundColor": PRIMARY_BG,
            "paddingAll": "20px"
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "spacing": "md",
            "contents": body_contents,
            "paddingAll": "20px"
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "spacing": "sm",
            "contents": [
                {
                    "type": "button",
                    "action": {
                        "type": "postback",
                        "label": "✅ ทำเสร็จแล้ว 🌿",
                        "data": json.dumps({"button_id": "confirm_breathing", "text": "ทำเสร็จแล้ว 🌿"}),
                        "displayText": "ทำเสร็จแล้ว 🌿"
                    },
                    "style": "primary",
                    "color": PRIMARY_ACCENT
                }
            ],
            "paddingAll": "16px"
        }
    }

def get_homework_flex_message(day, task_data=None):
    if not task_data:
        try:
            from activities.night import daily_tasks
            task_data = daily_tasks.get(day, {"task": "ลองอบกอดตัวเองและฝึกสร้างนิสัยรักตัวเอง พร้อมเข้าใจความเป็นคุณ"})
        except Exception:
            task_data = {"task": "ลองอบกอดตัวเองและฝึกสร้างนิสัยรักตัวเอง พร้อมเข้าใจความเป็นคุณ"}
    elif isinstance(task_data, str):
        task_data = {"task": task_data}

    task_text = task_data.get('task', 'ลองอบกอดตัวเองและฝึกสร้างนิสัยรักตัวเอง พร้อมเข้าใจความเป็นคุณ')
    return {
        "type": "bubble", "size": "mega",
        "header": { "type": "box", "layout": "vertical", "contents": [
            { "type": "text", "text": f"✨ กิจกรรมพักใจ (Day {day})", "weight": "bold", "color": PRIMARY_ACCENT_DARK, "size": "lg" }
        ], "backgroundColor": PRIMARY_BG, "paddingAll": "16px" },
        "body": { "type": "box", "layout": "vertical", "spacing": "md", "contents": [
            { "type": "box", "layout": "vertical", "contents": [
                { "type": "text", "text": "📖 ชวนทำกิจกรรมพักใจ", "weight": "bold", "size": "sm", "color": PRIMARY_TEXT },
                { "type": "text", "text": task_text, "size": "xs", "color": MUTED_TEXT, "wrap": True, "margin": "xs" }
            ]}
        ], "paddingAll": "20px" },
        "footer": { "type": "box", "layout": "vertical", "spacing": "sm", "contents": [
            { "type": "button", "action": { "type": "message", "label": "ขอบคุณนะ 🌿", "text": "ขอบคุณนะค่ะ 🌿" }, "style": "primary", "color": PRIMARY_ACCENT }
        ], "paddingAll": "16px" }
    }

def get_d1_flex_message(type_d1='pre', d1_url=None):
    if not d1_url:
        try:
            from config import GOOGLE_FORM_D1_URL
            d1_url = GOOGLE_FORM_D1_URL
        except Exception:
            d1_url = "https://docs.google.com/forms/d/e/1FAIpQLSdWRkj30Y5LvZBa5LG3ojsUaziHg0YKsMA3rmzXRuCZXwydSA/viewform?usp=dialog"

    title = "แบบสอบถามเกี่ยวกับการเมตตากรุณาต่อตนเอง (D1 : ก่อนการทดสอบ)" if type_d1 == 'pre' else "แบบสอบถามเกี่ยวกับการเมตตากรุณาต่อตนเอง (D1 : หลังการทดสอบ)"
    header_text = "📝 แบบสอบถาม D1 (ก่อนการทดสอบ)" if type_d1 == 'pre' else "📝 แบบสอบถาม D1"
    return {
        "type": "bubble",
        "header": { "type": "box", "layout": "vertical", "contents": [
            { "type": "text", "text": header_text, "weight": "bold", "color": PRIMARY_ACCENT_DARK, "size": "lg" }
        ], "backgroundColor": PRIMARY_BG, "paddingAll": "16px" },
        "body": { "type": "box", "layout": "vertical", "contents": [
            { "type": "text", "text": title, "weight": "bold", "size": "md", "color": PRIMARY_TEXT, "wrap": True },
            { "type": "text", "text": "ปุยใจขอรบกวนเวลาสักครู่ เพื่อทำแบบสอบถามเกี่ยวกับการเมตตากรุณาต่อตนเอง (D1) ผ่าน Google Form นะคะ 🌿", "size": "sm", "color": MUTED_TEXT, "wrap": True, "margin": "md" }
        ], "paddingAll": "20px" },
        "footer": { "type": "box", "layout": "vertical", "spacing": "sm", "contents": [
            { 
                "type": "button", 
                "action": { 
                    "type": "uri", 
                    "label": "เริ่มทำแบบสอบถาม D1 📝", 
                    "uri": d1_url
                }, 
                "style": "primary", 
                "color": PRIMARY_ACCENT 
            },
            { 
                "type": "button", 
                "action": { 
                    "type": "postback", 
                    "label": "กดยืนยันเมื่อทำเสร็จ 🌿", 
                    "data": json.dumps({"button_id": f"confirm_d1_{type_d1}", "text": f"ยืนยันทำ D1 {'ก่อนเริ่ม' if type_d1 == 'pre' else 'หลังกิจกรรม'}"}),
                    "displayText": f"ยืนยันทำ D1 {'ก่อนเริ่ม' if type_d1 == 'pre' else 'หลังกิจกรรม'}"
                }, 
                "style": "secondary", 
                "color": PRIMARY_ACCENT 
            },
            { 
                "type": "button", 
                "action": { 
                    "type": "postback", 
                    "label": "ข้ามขั้นตอน D1 🍃", 
                    "data": json.dumps({"button_id": f"skip_d1_{type_d1}", "text": "ข้ามแบบสอบถาม D1"}),
                    "displayText": "ข้ามแบบสอบถาม D1"
                }, 
                "style": "secondary", 
                "color": "#cbd5e1" 
            }
        ], "paddingAll": "16px" }
    }

def get_d1_question_flex_message(q_num, q_text, type_d1='pre'):
    return {
        "type": "bubble",
        "header": { "type": "box", "layout": "vertical", "contents": [
            { "type": "text", "text": f"📝 คำถามข้อที่ {q_num}/5", "weight": "bold", "color": PRIMARY_ACCENT_DARK, "size": "lg" }
        ], "backgroundColor": PRIMARY_BG, "paddingAll": "16px" },
        "body": { "type": "box", "layout": "vertical", "contents": [
            { "type": "text", "text": q_text, "weight": "bold", "size": "md", "color": PRIMARY_TEXT, "wrap": True }
        ], "paddingAll": "20px" },
        "footer": { "type": "box", "layout": "vertical", "spacing": "sm", "contents": [
            { 
                "type": "button", 
                "action": { 
                    "type": "postback", 
                    "label": "แทบไม่มี (0 คะแนน)", 
                    "data": json.dumps({"button_id": f"d1_{type_d1}_q{q_num}_0", "text": f"ข้อ {q_num}: แทบไม่มี (0 คะแนน)"}),
                    "displayText": f"ข้อ {q_num}: แทบไม่มี (0 คะแนน)"
                }, 
                "style": "secondary", 
                "color": PRIMARY_ACCENT 
            },
            { 
                "type": "button", 
                "action": { 
                    "type": "postback", 
                    "label": "เป็นบางครั้ง (1 คะแนน)", 
                    "data": json.dumps({"button_id": f"d1_{type_d1}_q{q_num}_1", "text": f"ข้อ {q_num}: เป็นบางครั้ง (1 คะแนน)"}),
                    "displayText": f"ข้อ {q_num}: เป็นบางครั้ง (1 คะแนน)"
                }, 
                "style": "secondary", 
                "color": PRIMARY_ACCENT 
            },
            { 
                "type": "button", 
                "action": { 
                    "type": "postback", 
                    "label": "เป็นบ่อยครั้ง (2 คะแนน)", 
                    "data": json.dumps({"button_id": f"d1_{type_d1}_q{q_num}_2", "text": f"ข้อ {q_num}: เป็นบ่อยครั้ง (2 คะแนน)"}),
                    "displayText": f"ข้อ {q_num}: เป็นบ่อยครั้ง (2 คะแนน)"
                }, 
                "style": "secondary", 
                "color": PRIMARY_ACCENT 
            },
            { 
                "type": "button", 
                "action": { 
                    "type": "postback", 
                    "label": "เป็นประจำ (3 คะแนน)", 
                    "data": json.dumps({"button_id": f"d1_{type_d1}_q{q_num}_3", "text": f"ข้อ {q_num}: เป็นประจำ (3 คะแนน)"}),
                    "displayText": f"ข้อ {q_num}: เป็นประจำ (3 คะแนน)"
                }, 
                "style": "secondary", 
                "color": PRIMARY_ACCENT 
            }
        ], "paddingAll": "16px" }
    }

def get_d1_results_flex_message(type_d1, score, level):
    return {
        "type": "bubble",
        "header": { "type": "box", "layout": "vertical", "contents": [
            { "type": "text", "text": "📝 บันทึกข้อมูลสำเร็จ", "weight": "bold", "color": PRIMARY_ACCENT_DARK, "size": "lg" }
        ], "backgroundColor": PRIMARY_BG, "paddingAll": "16px" },
        "body": { "type": "box", "layout": "vertical", "spacing": "md", "contents": [
            { "type": "text", "text": "แบบสอบถาม D1 เรียบร้อยค่ะ", "weight": "bold", "size": "md", "color": PRIMARY_TEXT },
            { "type": "text", "text": "ขอบคุณที่คุณสละเวลาทำแบบสอบถาม D1 นี้นะคะ ปุยใจได้นำข้อมูลนี้บันทึกเข้าระบบดูแลใจหลังบ้านอย่างปลอดภัยเรียบร้อยแล้วค่ะ การอนุญาตให้ตัวเองได้สำรวจและรับรู้ความรู้สึกของกายและใจในวันนี้ ถือเป็นก้าวเริ่มต้นที่ยอดเยี่ยมและสำคัญมากเลยนะคะ 🌿", "size": "sm", "color": SECONDARY_TEXT, "wrap": True }
        ], "paddingAll": "20px" },
        "footer": { "type": "box", "layout": "vertical", "contents": [
            { 
                "type": "button", 
                "action": { 
                    "type": "postback", 
                    "label": "คุยกับปุยใจต่อ 🌿", 
                    "data": json.dumps({"button_id": f"done_d1_{type_d1}", "text": "บันทึกผลการประเมินและคุยต่อ 🌿"}),
                    "displayText": "คุยกับปุยใจต่อ 🌿"
                }, 
                "style": "primary", 
                "color": PRIMARY_ACCENT 
            }
        ], "paddingAll": "16px" }
    }

def get_crisis_flex_message(mos_phone=None):
    return {
        "type": "bubble",
        "header": {
            "type": "box", "layout": "vertical", "contents": [
                { "type": "text", "text": "🚨 ติดต่อช่วยเหลือด่วน", "weight": "bold", "color": "#e11d48", "size": "lg" }
            ], "backgroundColor": "#fff1f2", "paddingAll": "16px"
        },
        "body": {
            "type": "box", "layout": "vertical", "contents": [
                { "type": "text", "text": "ปุยใจเป็นห่วงคุณนะคะ หากคุณรู้สึกไม่ปลอดภัย หรือต้องการใครคุยด้วย สามารถกดโทรด่วนช่องทางเหล่านี้ได้ทันทีค่ะ 🌿", "size": "sm", "color": "#4b5563", "wrap": True }
            ], "paddingAll": "20px"
        },
        "footer": {
            "type": "box", "layout": "vertical", "spacing": "sm", "contents": [
                { "type": "button", "action": { "type": "uri", "label": "📞 โทรสายด่วน 1323", "uri": "tel:1323" }, "style": "primary", "color": "#e11d48" }
            ], "paddingAll": "16px"
        }
    }

def get_d7_flex_message(d7_url=None):
    if not d7_url:
        try:
            from config import GOOGLE_FORM_D7_URL
            d7_url = GOOGLE_FORM_D7_URL
        except Exception:
            d7_url = "https://docs.google.com/forms/d/e/1FAIpQLSchTcCBae1-R3e8SOFbM2zBSDNcgVncnQfEFv_VyA2vy1_5wA/viewform?usp=dialog"

    return {
        "type": "bubble",
        "header": {
            "type": "box", "layout": "vertical", "contents": [
                { "type": "text", "text": "📝 แบบสอบถาม D7 (หลังการทดสอบ)", "weight": "bold", "color": PRIMARY_ACCENT_DARK, "size": "lg" }
            ], "backgroundColor": PRIMARY_BG, "paddingAll": "16px"
        },
        "body": {
            "type": "box", "layout": "vertical", "contents": [
                { "type": "text", "text": "แบบสอบถามเกี่ยวกับการเมตตากรุณาต่อตนเอง (D7 : หลังการทดสอบ)", "weight": "bold", "size": "md", "color": PRIMARY_TEXT, "wrap": True },
                { "type": "text", "text": "ปุยใจขอเชิญคุณทำแบบสอบถามเกี่ยวกับการเมตตากรุณาต่อตนเอง (D7 : หลังการทดสอบ) เพื่อประเมินผลการดูแลใจและแนวทางการเติบโตต่อไปนะคะ 🌿", "size": "sm", "color": SECONDARY_TEXT, "wrap": True, "margin": "md" }
            ], "paddingAll": "20px"
        },
        "footer": {
            "type": "box", "layout": "vertical", "spacing": "sm", "contents": [
                { "type": "button", "action": { "type": "uri", "label": "เริ่มทำแบบสอบถาม D7 📝", "uri": d7_url }, "style": "primary", "color": PRIMARY_ACCENT },
                { 
                    "type": "button", 
                    "action": { 
                        "type": "postback", 
                        "label": "กดยืนยันเมื่อทำเสร็จ 🌿", 
                        "data": json.dumps({"button_id": "confirm_d7", "text": "ยืนยันทำ D7 หลังกิจกรรม"}),
                        "displayText": "ยืนยันทำ D7 หลังกิจกรรม"
                    }, 
                    "style": "secondary", 
                    "color": PRIMARY_ACCENT 
                },
                { 
                    "type": "button", 
                    "action": { 
                        "type": "postback", 
                        "label": "ข้ามแบบสอบถาม D7 🍃", 
                        "data": json.dumps({"button_id": "skip_d7", "text": "ข้ามแบบสอบถาม D7"}),
                        "displayText": "ข้ามแบบสอบถาม D7"
                    }, 
                    "style": "secondary", 
                    "color": "#cbd5e1" 
                }
            ], "paddingAll": "16px"
        }
    }

def get_feedback_form_flex_message(feedback_url=None):
    if not feedback_url:
        try:
            from config import GOOGLE_FORM_FEEDBACK_URL
            feedback_url = GOOGLE_FORM_FEEDBACK_URL
        except Exception:
            feedback_url = "https://docs.google.com/forms/d/e/1FAIpQLSfisMbf0jImV0eK3i7lJMY-nsjFMmb_4iZpPz27WjZqzMZHzA/viewform?usp=dialog"

    buttons = []
    if feedback_url:
        buttons.append({
            "type": "button",
            "action": {
                "type": "uri",
                "label": "ทำแบบประเมินความพึงพอใจ 📝",
                "uri": feedback_url
            },
            "style": "primary",
            "color": PRIMARY_ACCENT
        })

    buttons.append({
        "type": "button",
        "action": {
            "type": "postback",
            "label": "กดยืนยันเมื่อทำเสร็จ 🌿",
            "data": json.dumps({"button_id": "confirm_feedback", "text": "ยืนยันทำแบบประเมินความพึงพอใจ"}),
            "displayText": "ยืนยันทำแบบประเมินความพึงพอใจ"
        },
        "style": "secondary",
        "color": PRIMARY_ACCENT
    })

    return {
        "type": "bubble",
        "header": {
            "type": "box", "layout": "vertical", "contents": [
                { "type": "text", "text": "📝 แบบประเมินความพึงพอใจ PUIJAI", "weight": "bold", "color": PRIMARY_ACCENT_DARK, "size": "lg" }
            ], "backgroundColor": PRIMARY_BG, "paddingAll": "16px"
        },
        "body": {
            "type": "box", "layout": "vertical", "contents": [
                { "type": "text", "text": "แบบสอบถามความพึงพอใจต่อการใช้งาน PUIJAI feedback", "weight": "bold", "size": "md", "color": PRIMARY_TEXT, "wrap": True },
                { "type": "text", "text": "ร่วมบอกเล่าความคิดเห็นและความพึงพอใจ เพื่อช่วยพัฒนาน้องปุยใจให้ดูแลใจได้ดียิ่งขึ้นได้เลยน้า 🌿", "size": "sm", "color": SECONDARY_TEXT, "wrap": True, "margin": "md" }
            ], "paddingAll": "20px"
        },
        "footer": {
            "type": "box", "layout": "vertical", "spacing": "sm", "contents": buttons,
            "paddingAll": "16px"
        }
    }

def get_registration_flex_message(reg_url):
    return {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "contents": [
                {
                    "type": "text",
                    "text": "📝 ลงทะเบียนเข้าใช้งาน ปุยใจ",
                    "weight": "bold",
                    "color": PRIMARY_ACCENT_DARK,
                    "size": "lg"
                }
            ],
            "backgroundColor": PRIMARY_BG,
            "paddingAll": "16px"
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "contents": [
                {
                    "type": "text",
                    "text": "ยินดีต้อนรับสู่ปุยใจค่ะ 🌿",
                    "size": "sm",
                    "color": PRIMARY_TEXT,
                    "wrap": True
                },
                {
                    "type": "text",
                    "text": "เพื่อความเป็นส่วนตัวและความปลอดภัยในการดูแลใจ รบกวนคุณลงทะเบียนก่อนเริ่มต้นพูดคุยกันนะคะ โดยการกรอกข้อมูลสั้นๆ ผ่าน Google Form ลิงก์ด้านล่างนี้ได้เลยค่ะ",
                    "size": "sm",
                    "color": SECONDARY_TEXT,
                    "wrap": True,
                    "margin": "md"
                }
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
                    "action": {
                        "type": "uri",
                        "label": "ลงทะเบียนที่นี่ 📝",
                        "uri": reg_url
                    },
                    "style": "primary",
                    "color": "#0d9488"
                },
                {
                    "type": "button",
                    "action": {
                        "type": "postback",
                        "label": "ลงทะเบียนเสร็จแล้ว / ยืนยัน ✨",
                        "data": json.dumps({"button_id": "confirm_registration", "text": "ลงทะเบียนเสร็จแล้ว / ยืนยัน ✨"}),
                        "displayText": "ลงทะเบียนเสร็จแล้ว / ยืนยัน ✨"
                    },
                    "style": "secondary",
                    "color": "#e2e8f0"
                },
                {
                    "type": "button",
                    "action": {
                        "type": "postback",
                        "label": "ข้ามการลงทะเบียน (คุยกับปุยใจเลย) ☁️",
                        "data": json.dumps({"button_id": "skip_registration", "text": "ข้ามการลงทะเบียน (คุยกับปุยใจเลย) ☁️"}),
                        "displayText": "ข้ามการลงทะเบียน (คุยกับปุยใจเลย) ☁️"
                    },
                    "style": "secondary",
                    "color": "#cbd5e1"
                }
            ],
            "paddingAll": "16px"
        }
    }

def get_registration_success_flex_message(name=None):
    display_name = name or "ผู้ใช้งาน"
    return {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "contents": [
                {
                    "type": "text",
                    "text": "🎉 ลงทะเบียนสำเร็จเรียบร้อย!",
                    "weight": "bold",
                    "color": "#166534",
                    "size": "lg"
                }
            ],
            "backgroundColor": "#f0fdf4",
            "paddingAll": "16px"
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "contents": [
                {
                    "type": "text",
                    "text": f"ยินดีต้อนรับคุณ {display_name} เข้าสู่ปุยใจนะคะ 🌿",
                    "weight": "bold",
                    "size": "md",
                    "color": PRIMARY_TEXT,
                    "wrap": True
                },
                {
                    "type": "text",
                    "text": "ปุยใจได้รับข้อมูลเรียบร้อยแล้ว ตอนนี้คุณสามารถเริ่มพูดคุย แบ่งปันความรู้สึก หรือทำกิจกรรมร่วมกับปุยใจได้เลยค่ะ 💛",
                    "size": "sm",
                    "color": SECONDARY_TEXT,
                    "wrap": True,
                    "margin": "md"
                }
            ],
            "paddingAll": "20px"
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "contents": [
                {
                    "type": "button",
                    "action": {
                        "type": "message",
                        "label": "เริ่มคุยกับปุยใจ ✨",
                        "text": "พร้อมเริ่ม"
                    },
                    "style": "primary",
                    "color": "#166534"
                }
            ],
            "paddingAll": "16px"
        }
    }
