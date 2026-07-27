import json

# The 9 core practices of the Puijai Practice Library
PRACTICES = {
    "AV-B01": {
        "title": "AV-B01: คลายกายที่กำลังต้าน",
        "base": "body",
        "axis": "aversion",
        "duration": "90–120 วินาที",
        "use_case": "โกรธ หงุดหงิด รับไม่ได้ ตึง กรามแน่น ไหล่แข็ง มือเกร็ง หน้าอกแน่น",
        "steps": [
            {
                "index": 1,
                "duration": "15 วินาที",
                "text": "ตอนนี้ยังไม่ต้องทำให้ความโกรธหาย\nแค่ลองกลับมาดูร่างกายที่กำลังรับเรื่องนี้อยู่"
            },
            {
                "index": 2,
                "duration": "20 วินาที",
                "text": "ลองสังเกตเบา ๆ ว่า ตอนนี้กายส่วนไหนตึงที่สุด\nกราม ไหล่ มือ หน้าอก ท้อง หรือหัว\n\nไม่ต้องเปลี่ยนทันที แค่รู้ว่าตรงนั้นกำลังต้านอยู่ก็พอ"
            },
            {
                "index": 3,
                "duration": "30 วินาที",
                "text": "ลองผ่อนตรงนั้นลงแค่นิดเดียว ประมาณ 30 %\nไม่ต้องคลายหมด แค่ให้ร่างกายรู้ว่าไม่ต้องสู้เต็มแรงตลอดเวลา\n\nหายใจออกช้า ๆ 2 รอบ\nตอนหายใจออก ลองบอกกายว่า\n'ตรงนี้ปลอดภัยขึ้นได้นิดหนึ่ง'"
            },
            {
                "index": 4,
                "duration": "25 วินาที",
                "text": "ให้คุณลองเลือกพูดหนึ่งประโยคในใจเบาๆ นะคะ:\n\n• \"ตรงนี้ตึงได้ และฉันค่อย ๆ อยู่กับมันได้\"\n• \"ฉันขอให้ร่างกายรู้สึกสบายมากขึ้น\"\n• \"ตอนนี้ยังไม่เป็นไร ยังไม่ต้องทำอะไรก็ได้\""
            },
            {
                "index": 5,
                "duration": "15 วินาที",
                "text": "ลองสังเกตอีกครั้งว่า กราม ไหล่ มือ หรือหน้าอก ต่างจากเมื่อกี้นิดหนึ่งไหม"
            }
        ],
        "diff_check_question": "หลังลองคลายกายที่กำลังต้านเมื่อกี้ ตรงนั้นต่างจากก่อนเริ่มไหม"
    },
    "AV-T01": {
        "title": "AV-T01: วางประโยค \"มันไม่ควรเกิด\" ลงชั่วคราว",
        "base": "thought",
        "axis": "aversion",
        "duration": "90–120 วินาที",
        "use_case": "มีความคิดวน เช่น \"ทำไมต้องเป็นแบบนี้\" \"มันไม่ควรเกิด\" \"รับไม่ได้\" \"เขาไม่ควรทำแบบนี้\"",
        "steps": [
            {
                "index": 1,
                "duration": "20 วินาที",
                "text": "ลองดูเบา ๆ ว่า ตอนนี้ในหัวมีประโยคไหนดังที่สุด\nอาจเป็นคำว่า 'ทำไมต้องเป็นแบบนี้'\n'มันไม่ควรเกิด'\nหรือ 'รับไม่ได้'\n\nไม่ต้องไล่ประโยคนี้ออก แค่เห็นว่ามันกำลังดังอยู่"
            },
            {
                "index": 2,
                "duration": "20 วินาที",
                "text": "ลองเรียกมันเบา ๆ ว่า\n'นี่คือประโยคที่ใจกำลังต่อต้าน'\n\nไม่ต้องตัดสินว่าถูกหรือผิด แค่รู้ว่าใจมีประโยคนี้อยู่"
            },
            {
                "index": 3,
                "duration": "30 วินาที",
                "text": "ลองนึกภาพว่าประโยคนี้ถูกวางไว้ข้างหน้าเรา\nไม่ต้องอยู่กลางอก\nไม่ต้องอยู่กลางหัว\nแค่วางไว้ห่างออกไปนิดหนึ่ง\n\nแล้วหายใจออกช้า ๆ 2 รอบ"
            },
            {
                "index": 4,
                "duration": "25 วินาที",
                "text": "ให้คุณลองเลือกพูดหนึ่งประโยคในใจเบาๆ นะคะ:\n\n• \"ฉันเห็นแล้วว่าความคิดนี้กำลังดัง\"\n• \"ฉันยังไม่ต้องเถียงกับมันตอนนี้\"\n• \"ฉันขอพักจากความคิดนี้สักพัก\"\n• \"เรื่องนี้ไม่ง่าย และฉันยังไม่ต้องรีบตอบโต้\""
            },
            {
                "index": 5,
                "duration": "15 วินาที",
                "text": "ลองดูว่าเมื่อวางประโยคนี้ออกไปนิดหนึ่ง หัวหรือหน้าอกต่างจากเมื่อกี้ไหม"
            }
        ],
        "diff_check_question": "หลังลองวางประโยคนี้ลงชั่วคราว ตรงนั้นต่างจากก่อนเริ่มไหม"
    },
    "AV-H01": {
        "title": "AV-H01: พูดกับหัวใจที่กำลังโกรธ",
        "base": "heart",
        "axis": "aversion",
        "duration": "90–120 วินาที",
        "use_case": "โกรธ รับไม่ได้ และเริ่มซ้ำเติมตัวเองว่าไม่น่าโกรธ ไม่ควรรู้สึกแบบนี้",
        "steps": [
            {
                "index": 1,
                "duration": "15 วินาที",
                "text": "ถ้าพอไหว ลองวางมือเบา ๆ ที่อก\nหรือถ้าไม่สะดวก แค่วางความสนใจไว้ตรงกลางอกก็ได้ค่ะ"
            },
            {
                "index": 2,
                "duration": "20 วินาที",
                "text": "ลองพูดกับหัวใจตัวเองในใจเบาๆ ว่า\n'ตรงนี้ไม่ง่ายเลย'\n\nไม่ต้องทำให้โกรธหาย แค่ยอมรับว่าหัวใจกำลังเจอเรื่องที่รับยาก"
            },
            {
                "index": 3,
                "duration": "30 วินาที",
                "text": "ให้คุณลองเลือกพูดประโยคเหล่านี้ช้า ๆ ในใจนะคะ:\n\n• \"ฉันโกรธได้ โดยไม่ต้องทำร้ายจิตใจตัวเองซ้ำ\"\n• \"ความโกรธกำลังบอกว่ามีบางอย่างสำคัญ\"\n• \"ฉันขออยู่กับตัวเองอย่างอ่อนโยนขึ้นนิดหนึ่ง\""
            },
            {
                "index": 4,
                "duration": "25 วินาที",
                "text": "ลองหายใจออกช้า ๆ\nแล้วบอกหัวใจว่า\n'ตอนนี้ฉันยังอยู่ตรงนี้'\n'ฉันยังไม่ต้องกดดันตัวเองเพิ่ม'\n'ตรงนี้ยังไม่เป็นไรก็ได้'"
            },
            {
                "index": 5,
                "duration": "15 วินาที",
                "text": "ลองสังเกตว่า ข้างในยังแข็งเท่าเดิม คลายลงนิดหนึ่ง หรือชัดขึ้นกว่าเดิม"
            }
        ],
        "diff_check_question": "หลังพูดกับหัวใจที่กำลังโกรธเมื่อกี้ ตรงนั้นต่างจากก่อนเริ่มไหม"
    },
    "CR-B01": {
        "title": "CR-B01: ประคองแรงตกในอกหรือท้อง",
        "base": "body",
        "axis": "craving_disappointment",
        "duration": "90–120 วินาที",
        "use_case": "ผิดหวัง เฟล ใจตก ใจโหวง อกหนัก ท้องหนัก เหมือนแรงหาย",
        "steps": [
            {
                "index": 1,
                "duration": "20 วินาที",
                "text": "ลองสังเกตเบา ๆ ว่า ความผิดหวังหรือความเสียใจไปอยู่ตรงไหนในร่างกาย\nอก ท้อง คอ หัว หรือส่วนอื่น\n\nไม่ต้องไล่มันออก แค่รู้ว่ามันอยู่ตรงไหน"
            },
            {
                "index": 2,
                "duration": "25 วินาที",
                "text": "ถ้าพอไหว ลองวางมือเบา ๆ ตรงจุดนั้น หรือวางมือที่อกแทนก็ได้ค่ะ\n\nให้มือเป็นเหมือนพื้นที่อุ่น ๆ ที่ช่วยประคองตรงนี้ไว้"
            },
            {
                "index": 3,
                "duration": "25 วินาที",
                "text": "หายใจเข้าเบา ๆ\nหายใจออกช้า ๆ\nแล้วลองบอกตรงนั้นว่า\n'ฉันเห็นแล้วว่าตรงนี้เจ็บ'"
            },
            {
                "index": 4,
                "duration": "25 วินาที",
                "text": "ให้คุณลองเลือกพูดหนึ่งประโยคในใจช้า ๆ ชัด ๆ นะคะ:\n\n• \"ฉันผิดหวังได้ โดยไม่ต้องดุตัวเองซ้ำ\"\n• \"แม้สิ่งที่หวังยังไม่เกิด แต่ฉันยังควรได้รับความอ่อนโยน\"\n• \"ตรงนี้เจ็บได้ และฉันอยู่กับมันเบา ๆ ได้\"\n• \"ตอนนี้ยังไม่ต้องรีบดีขึ้นก็ได้\""
            },
            {
                "index": 5,
                "duration": "15 วินาที",
                "text": "ลองสังเกตว่า จุดที่อกหรือท้องยังหนักเท่าเดิม เบาลงนิดหนึ่ง หรือชัดขึ้น"
            }
        ],
        "diff_check_question": "หลังลองประคองแรงตกในกายเมื่อกี้ ตรงนั้นต่างจากก่อนเริ่มไหม"
    },
    "CR-T01": {
        "title": "CR-T01: วางภาพที่หวังกับภาพที่เกิดจริง",
        "base": "thought",
        "axis": "craving_disappointment",
        "duration": "90–120 วินาที",
        "use_case": "คิดวนว่า \"น่าจะดีกว่านี้\" \"ทำไมไม่เป็นแบบที่หวัง\" \"มันพังไปแล้ว\"",
        "steps": [
            {
                "index": 1,
                "duration": "20 วินาที",
                "text": "ลองดูเบา ๆ ว่า ใจเคยหวังให้เรื่องนี้เป็นแบบไหน\nไม่ต้องเล่าออกมาก็ได้นะคะ\nแค่เห็นภาพนั้นในใจสั้น ๆ"
            },
            {
                "index": 2,
                "duration": "20 วินาที",
                "text": "แล้วลองเห็นอีกภาพหนึ่ง คือสิ่งที่เกิดขึ้นจริงตอนนี้\nภาพนี้อาจไม่ใช่สิ่งที่อยากได้\nแค่เห็นว่ามันอยู่ตรงนี้"
            },
            {
                "index": 3,
                "duration": "30 วินาที",
                "text": "ลองนึกว่าเราวางภาพที่หวังไว้ข้างหนึ่ง\nและวางภาพจริงไว้ข้างหนึ่ง\n\nยังไม่ต้องตัดสินว่าภาพไหนผิด\nยังไม่ต้องหาคำตอบว่าจะทำอย่างไรต่อ"
            },
            {
                "index": 4,
                "duration": "25 วินาที",
                "text": "ให้คุณลองเลือกพูดหนึ่งประโยคในใจเบาๆ นะคะ:\n\n• \"ตอนนี้มันยังไม่เป็นอย่างที่หวัง\"\n• \"ฉันเห็นความต่างระหว่างสิ่งที่หวังกับสิ่งที่เกิดจริง\"\n• \"ความผิดหวังนี้ไม่ได้แปลว่าทุกอย่างพัง\"\n• \"คุณค่าของฉันยังไม่หายไปกับผลลัพธ์นี้\""
            },
            {
                "index": 5,
                "duration": "15 วินาที",
                "text": "ลองดูว่าเมื่อวางสองภาพลงชั่วคราว ความคิดยังแน่นเท่าเดิมหรือมีพื้นที่ขึ้นนิดหนึ่งไหม"
            }
        ],
        "diff_check_question": "หลังลองวางภาพที่หวังกับภาพจริงเมื่อกี้ ตรงนั้นต่างจากก่อนเริ่มไหม"
    },
    "CR-H01": {
        "title": "CR-H01: พูดกับหัวใจที่ผิดหวัง",
        "base": "heart",
        "axis": "craving_disappointment",
        "duration": "90–120 วินาที",
        "use_case": "ผิดหวัง เสียใจ น้อยใจ เฟล รู้สึกไม่ดีพอ หรือรู้สึกว่าตัวเองพลาด",
        "steps": [
            {
                "index": 1,
                "duration": "15 วินาที",
                "text": "ลองกลับมาหาหัวใจตัวเองสักครู่ค่ะ\n\nไม่ต้องทำให้เข้มแข็ง\nไม่ต้องรีบหายจากความผิดหวัง"
            },
            {
                "index": 2,
                "duration": "25 วินาที",
                "text": "ลองพูดความจริง in ใจอย่างอ่อนโยนว่า:\n\n• \"ฉันรู้ว่าตรงนี้ผิดหวังมาก\"\n• \"ฉันรู้ว่ามันไม่เป็นอย่างที่หวัง\"\n• \"ตรงนี้เจ็บได้\""
            },
            {
                "index": 3,
                "duration": "30 วินาที",
                "text": "ให้ลองเลือกพูดหนึ่งประโยคในใจเบาๆ นะคะ:\n\n• \"ฉันไม่ต้องซ้ำเติมตัวเองเพราะเรื่องนี้\"\n• \"ฉันยังควรได้รับความอ่อนโยน\"\n• \"แม้วันนี้ไม่เป็นอย่างที่หวัง ฉันยังมีค่ามากพอ\"\n• \"ฉันขออยู่กับตัวเองอย่างอบอุ่นกว่านี้นิดหนึ่ง\""
            },
            {
                "index": 4,
                "duration": "25 วินาที",
                "text": "ลองถามหัวใจเบา ๆ ว่า\nตอนนี้มีอะไรเล็กมาก ๆ ที่พอชื่นใจได้ไหม\nอาจเป็นการได้หยุด การได้พูดออกมา หรือการที่ตัวเองยังอยู่ตรงนี้\n\n(ถ้าไม่มี ก็ไม่เป็นไรนะคะ)"
            },
            {
                "index": 5,
                "duration": "15 วินาที",
                "text": "ลองสังเกตว่า หัวใจยังหนักเท่าเดิม เบาลงนิดหนึ่ง หรือรู้สึกได้รับการเห็นใจขึ้นเล็กน้อยไหม"
            }
        ],
        "diff_check_question": "หลังลองพูดกับหัวใจที่ผิดหวังเมื่อกี้ ตรงนั้นต่างจากก่อนเริ่มไหม"
    },
    "CF-B01": {
        "title": "CF-B01: กลับมาที่จุดสัมผัส 3 จุด",
        "base": "body",
        "axis": "confusion",
        "duration": "90–120 วินาที",
        "use_case": "มึน งง เบลอ เฉย ชา ไม่มีคำ จับความรู้สึกไม่ได้",
        "steps": [
            {
                "index": 1,
                "duration": "15 วินาที",
                "text": "ถ้าตอนนี้ยังไม่รู้ว่ารู้สึกอะไร ไม่เป็นไรนะคะ\nเราไม่ต้องรีบหาคำตอบทันที"
            },
            {
                "index": 2,
                "duration": "20 วินาที",
                "text": "จุดสัมผัสที่ 1 — เท้า\n\nลองรับรู้ว่าเท้าแตะพื้นอยู่\nไม่ต้องคิดอะไรเพิ่ม แค่รู้ว่าเท้ายังอยู่ตรงนี้"
            },
            {
                "index": 3,
                "duration": "20 วินาที",
                "text": "จุดสัมผัสที่ 2 — หลังหรือที่นั่ง\n\nลองรับรู้ว่าหลังหรือร่างกายส่วนหนึ่งกำลังแตะพนัก เก้าอี้ หรือพื้นที่รองรับอยู่\nมีบางอย่างกำลังรองรับกายอยู่ตอนนี้"
            },
            {
                "index": 4,
                "duration": "20 วินาที",
                "text": "จุดสัมผัสที่ 3 — มือ\n\nลองให้มือแตะกันเบา ๆ\nหรือวางมือไว้ที่ตัก\nรู้สึกถึงน้ำหนักมือของตัวเอง"
            },
            {
                "index": 5,
                "duration": "25 วินาที",
                "text": "ให้คุณลองเลือกพูดหนึ่งประโยคในใจเบาๆ นะคะ:\n\n• \"กายยังอยู่ตรงนี้\"\n• \"ตอนนี้ยังไม่ต้องรู้ชัดก็ได้\"\n• \"ฉันกลับมาหาตัวเองผ่านกายได้\"\n• \"ตรงนี้ปลอดภัยขึ้นนิดหนึ่ง\""
            },
            {
                "index": 6,
                "duration": "10 วินาที",
                "text": "ลองดูว่าความมึนยังเท่าเดิม หรือกายชัดขึ้นนิดหนึ่งไหม"
            }
        ],
        "diff_check_question": "หลังกลับมาที่จุดสัมผัส 3 จุดเมื่อกี้ ตรงนั้นต่างจากก่อนเริ่มไหม"
    },
    "CF-T01": {
        "title": "CF-T01: พักจากคำถามว่า \"ฉันเป็นอะไร\"",
        "base": "thought",
        "axis": "confusion",
        "duration": "90–120 วินาที",
        "use_case": "คิดไม่ออก blank จับต้นชนปลายไม่ได้ งงกับตัวเอง มีคำถามว่า \"ฉันเป็นอะไร\"",
        "steps": [
            {
                "index": 1,
                "duration": "20 วินาที",
                "text": "ลองดูว่าในหัวมีคำถามประมาณนี้อยู่ไหม\n'ฉันเป็นอะไร'\n'ทำไมฉันเป็นแบบนี้'\n'ทำไมยังไม่รู้สึกอะไร'\n\nไม่ต้องตอบคำถามนี้ตอนนี้ แค่เห็นว่ามันอยู่ตรงนั้น"
            },
            {
                "index": 2,
                "duration": "25 วินาที",
                "text": "ลองนึกว่าคำถามนี้ถูกวางไว้ข้างหน้า\nไม่ต้องลบทิ้ง\nไม่ต้องตอบทันที\nแค่วางมันลงสักครู่"
            },
            {
                "index": 3,
                "duration": "30 วินาที",
                "text": "ให้คุณลองเลือกประโยคพักใจ และอ่าน in ใจช้า ๆ 2 รอบนะคะ:\n\n• \"ตอนนี้ยังไม่รู้ก็ไม่เป็นไร\"\n• \"ฉันไม่ต้องเข้าใจตัวเองทันที\"\n• \"ยังไม่มีคำตอบทั้งหมดตอนนี้ก็ได้\"\n• \"ความมึนตรงนี้ไม่ได้แปลว่าฉันแย่\"\n• \"ค่อย ๆ รู้ทีละนิดก็ได้\""
            },
            {
                "index": 4,
                "duration": "20 วินาที",
                "text": "ลองหายใจออกช้า ๆ\nแล้วบอกตัวเองว่า\n'ตอนนี้ขอมีพื้นที่ให้ยังไม่รู้'"
            },
            {
                "index": 5,
                "duration": "15 วินาที",
                "text": "ลองดูว่าความคิดยังแน่นเท่าเดิม หรือมีช่องว่างขึ้นนิดหนึ่งไหม"
            }
        ],
        "diff_check_question": "หลังพักจากคำถามว่า 'ฉันเป็นอะไร' เมื่อกี้ ตรงนั้นต่างจากก่อนเริ่มไหม"
    },
    "CF-H01": {
        "title": "CF-H01: พูดกับหัวใจที่ยังไม่มีคำ",
        "base": "heart",
        "axis": "confusion",
        "duration": "90–120 วินาที",
        "use_case": "เฉย ว่าง ชา ไม่มีคำ ไม่รู้ว่ารู้สึกอะไร แต่ยังอยากอยู่กับตัวเองนิดหนึ่ง",
        "steps": [
            {
                "index": 1,
                "duration": "20 วินาที",
                "text": "ตอนนี้ถ้ายังไม่มีคำให้ความรู้สึก ก็ไม่เป็นไรนะคะ\nเราไม่ต้องบังคับหัวใจให้ตอบทันที"
            },
            {
                "index": 2,
                "duration": "20 วินาที",
                "text": "ลองวางมือที่อก หรือวางความสนใจไว้ตรงอกเบา ๆ\nไม่ต้องรู้สึกอะไรชัดก็ได้ แค่อยู่ตรงนี้กับตัวเอง"
            },
            {
                "index": 3,
                "duration": "35 วินาที",
                "text": "ให้ลองพูดกับหัวใจตัวเองในใจช้า ๆ นะคะ:\n\n• \"ตอนนี้ยังไม่มีคำก็ไม่เป็นไร\"\n• \"ฉันไม่ต้องรีบรู้สึกให้ถูก\"\n• \"ฉันยังอยู่ตรงนี้กับตัวเองได้\"\n• \"หัวใจไม่ต้องถูกบังคับให้ตอบทันที\""
            },
            {
                "index": 4,
                "duration": "25 วินาที",
                "text": "ลองถามหัวใจเบา ๆ ว่า\nตอนนี้ต้องการความอุ่น ความเงียบ หรือพื้นที่ว่างมากกว่ากัน\n\n(ถ้ายังตอบไม่ได้ ให้ใช้ประโยคนี้แทนค่ะ: 'แค่อยู่ตรงนี้ได้ ก็มากพอแล้ว')"
            },
            {
                "index": 5,
                "duration": "15 วินาที",
                "text": "ลองสังเกตว่า ความเฉยหรือความมึนยังเหมือนเดิม หรือมีความอ่อนโยนเพิ่มขึ้นนิดหนึ่งไหม"
            }
        ],
        "diff_check_question": "หลังพูดกับหัวใจที่ยังไม่มีคำเมื่อกี้ ตรงนั้นต่างจากก่อนเริ่มไหม"
    }
}

# HSL-derived colors for themed aesthetics
THEMES = {
    "body": {
        "primary_color": "#0d9488",    # Teal 600
        "bg_header": "#f0fdfa",        # Teal 50
        "bg_footer": "#f0fdfa",
        "bullet": "🟢"
    },
    "thought": {
        "primary_color": "#0284c7",    # Sky 600
        "bg_header": "#f0f9ff",        # Sky 50
        "bg_footer": "#f0f9ff",
        "bullet": "🔵"
    },
    "heart": {
        "primary_color": "#e11d48",    # Rose 600
        "bg_header": "#fff1f2",        # Rose 50
        "bg_footer": "#fff1f2",
        "bullet": "❤️"
    }
}

def get_practice_step_flex(practice_code, step_index):
    """Generates a beautiful, themed LINE Flex Message for a specific step of an exercise."""
    practice = PRACTICES.get(practice_code)
    if not practice:
        return None
        
    steps = practice["steps"]
    total_steps = len(steps)
    step = steps[step_index - 1]
    
    base_type = practice["base"]
    # pyrefly: ignore [no-matching-overload]
    theme = THEMES.get(base_type, THEMES["thought"])
    primary_color = theme["primary_color"]
    bg_header = theme["bg_header"]
    
    # Generate progress bar indicators (visual box items)
    progress_contents = []
    for i in range(1, total_steps + 1):
        is_active = i <= step_index
        progress_contents.append({
            "type": "box",
            "layout": "vertical",
            "backgroundColor": primary_color if is_active else "#e2e8f0",
            "height": "6px",
            "cornerRadius": "3px",
            "flex": 1
        })
        
    flex_content = {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "contents": [
                {
                    "type": "text",
                    "text": practice["title"],
                    "weight": "bold",
                    "color": primary_color,
                    "size": "md"
                },
                {
                    "type": "text",
                    "text": f"🎯 เป้าหมาย: {practice['use_case']}",
                    "size": "xxs",
                    "color": "#64748b",
                    "margin": "xs",
                    "wrap": True
                },
                {
                    "type": "box",
                    "layout": "horizontal",
                    "spacing": "xs",
                    "margin": "md",
                    "contents": progress_contents
                },
                {
                    "type": "text",
                    # pyrefly: ignore [bad-index]
                    "text": f"ขั้นตอนที่ {step_index}/{total_steps} (ใช้เวลาประมาณ {step['duration']})",
                    "size": "xs",
                    "color": primary_color,
                    "weight": "bold",
                    "margin": "xs"
                }
            ],
            "backgroundColor": bg_header,
            "paddingAll": "16px"
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "contents": [
                {
                    "type": "text",
                    # pyrefly: ignore [bad-index]
                    "text": step["text"],
                    "size": "sm",
                    "color": "#334155",
                    "wrap": True,
                    "lineSpacing": "6px"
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
                        "label": "ถัดไป 🌿" if step_index < total_steps else "ดูผลต่างกันนิดหนึ่ง 🌿",
                        "data": json.dumps({
                            "button_id": f"practice_next_{practice_code}_{step_index}",
                            "text": "ถัดไป"
                        }),
                        "displayText": "ถัดไป"
                    },
                    "style": "primary",
                    "color": primary_color
                },
                {
                    "type": "button",
                    "action": {
                        "type": "postback",
                        "label": "หยุดทำแบบฝึกหัด 🛑",
                        "data": json.dumps({
                            "button_id": f"practice_stop_{practice_code}_{step_index}",
                            "text": "หยุดทำแบบฝึกหัด"
                        }),
                        "displayText": "หยุดทำแบบฝึกหัด"
                    },
                    "style": "link",
                    "color": "#ef4444"
                }
            ],
            "paddingAll": "16px"
        }
    }
    
    return flex_content

def get_diff_check_flex(practice_code, question):
    """Generates the Difference Check Flex Message card with rating options."""
    ratings = [
        ("เหมือนเดิม", "#64748b", "practice_diff_same"),
        ("เบาลงนิดหนึ่ง", "#0d9488", "practice_diff_better"),
        ("ชัดขึ้น", "#0284c7", "practice_diff_clearer"),
        ("ไม่แน่ใจ", "#f59e0b", "practice_diff_notsure"),
        ("หนักขึ้น 🚨", "#ef4444", "practice_diff_worse")
    ]
    
    buttons = []
    for label, color, button_key in ratings:
        clean_label = label.replace(" 🚨", "")
        buttons.append({
            "type": "button",
            "action": {
                "type": "postback",
                "label": label,
                "data": json.dumps({
                    "button_id": f"{button_key}_{practice_code}",
                    "text": clean_label
                }),
                "displayText": clean_label
            },
            "style": "secondary",
            "color": color,
            "size": "sm"
        })
        
    flex_content = {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "contents": [
                {
                    "type": "text",
                    "text": "🔍 สำรวจความรู้สึกหลังฝึก",
                    "weight": "bold",
                    "color": "#6366f1", # Indigo
                    "size": "md"
                }
            ],
            "backgroundColor": "#f5f3ff", # Purple 50
            "paddingAll": "16px"
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "contents": [
                {
                    "type": "text",
                    "text": question,
                    "size": "sm",
                    "color": "#1f2937",
                    "weight": "bold",
                    "wrap": True
                }
            ],
            "paddingAll": "20px"
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "spacing": "sm",
            "contents": buttons,
            "paddingAll": "16px"
        }
    }
    
    return flex_content

def get_practice_offer_flex(practice_code, bot_reply=None):
    """Generates the invitation Flex Message for the recommended practice."""
    practice = PRACTICES.get(practice_code)
    if not practice:
        return None
        
    title = practice.get("title", practice_code)
    use_case = practice.get("use_case", "")
    
    body_contents = [
        {
            "type": "text",
            "text": f"📖 {title}",
            "weight": "bold",
            "size": "md",
            "color": "#111827",
            "wrap": True
        }
    ]
    
    if use_case:
        body_contents.append({
            "type": "text",
            "text": f"💡 เหมาะสำหรับ: {use_case}",
            "size": "xs",
            "color": "#0d9488",
            "wrap": True,
            "margin": "xs"
        })
        
    if bot_reply:
        # Clean any separator markers
        clean_text = bot_reply.replace("\n---\n", "\n\n").replace("---", "").strip()
        body_contents.append({
            "type": "separator",
            "margin": "md"
        })
        body_contents.append({
            "type": "text",
            "text": clean_text,
            "size": "sm",
            "color": "#4b5563",
            "wrap": True,
            "lineSpacing": "4px",
            "margin": "md"
        })

    return {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "contents": [
                {
                    "type": "text",
                    "text": "🌿 ชวนดูแลใจสั้นๆ",
                    "weight": "bold",
                    "color": "#0d9488",
                    "size": "lg"
                }
            ],
            "backgroundColor": "#f0fdfa",
            "paddingAll": "16px"
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "contents": body_contents,
            "paddingAll": "20px"
        },
        "footer": {
            "type": "box",
            "layout": "horizontal",
            "spacing": "md",
            "contents": [
                {
                    "type": "button",
                    "action": {
                        "type": "postback",
                        "label": "ลองทำเลย 🌿",
                        "data": json.dumps({"button_id": f"start_practice_{practice_code}", "text": "พร้อมทำแบบฝึกหัด"}),
                        "displayText": "พร้อมทำแบบฝึกหัด"
                    },
                    "style": "primary",
                    "color": "#0d9488"
                },
                {
                    "type": "button",
                    "action": {
                        "type": "postback",
                        "label": "ยังไม่อยากทำ 🍃",
                        "data": json.dumps({"button_id": f"skip_practice_{practice_code}", "text": "ยังไม่อยากทำ"}),
                        "displayText": "ยังไม่อยากทำ"
                    },
                    "style": "secondary",
                    "color": "#64748b"
                }
            ],
            "paddingAll": "16px"
        }
    }

