# คู่มือสำหรับ AI coding agent ในโครงการ Puijai

เอกสารหลักที่ควรอ่านก่อนแก้ไขโค้ดคือ [README.md](../README.md), [PRODUCT.md](../PRODUCT.md), [FLOW_เริ่มจนจบ.md](../FLOW_เริ่มจนจบ.md) และ [SUCCESS_STEPS.md](../SUCCESS_STEPS.md)

## โครงสร้างหลัก
- [backend/app.py](../backend/app.py) คือ entry point ของ Flask API และ route หลัก เช่น registration, cron reminder, analytics
- [backend/chat_handler.py](../backend/chat_handler.py) เป็นหัวใจของสถานะแชทบอท การจัดการ LINE webhook และ flow ของ 7-day program
- [backend/config.py](../backend/config.py) กำหนดค่าเริ่มต้นของ user state, daily tasks, URLs ของ Google Forms และ env loading
- [backend/gemini_service.py](../backend/gemini_service.py) คือ wrapper ของ Gemini ที่มี fallback, retry, cache และ metrics
- [backend/database.py](../backend/database.py) จัดการ persistence และ session store
- [Code_Registration.js](../Code_Registration.js), [Code_RQ.js](../Code_RQ.js) และ [Code_ST5.js](../Code_ST5.js) เป็น Google Apps Script ที่เชื่อมกับฟอร์ม/ชีต

## แนวปฏิบัติสำคัญ
- ใช้ภาษา Python พร้อม Flask และคงสไตล์ 4-space indentation, logging ที่มีบริบทชัดเจน และ import ที่จัดกลุ่มอย่างเป็นระเบียบ
- เมื่อแก้ flow ของแชทบอท ให้คงความสอดคล้องกับ state schema ใน [backend/config.py](../backend/config.py) และใช้ get_user_state/save_db จาก [backend/chat_handler.py](../backend/chat_handler.py) แทนการสร้าง state ใหม่โดยตรง
- การตอบกลับผ่าน LINE ควรสั้น กระชับ อบอุ่น และให้ความรู้สึกเป็นกันเอง โดยหลีกเลี่ยงคำศัพท์ทางวิชาการหรือคำสอนที่หนักเกินไป
- สำหรับการเรียก Gemini ให้ใช้ฟังก์ชันที่มีอยู่ใน [backend/gemini_service.py](../backend/gemini_service.py) เช่น generate_content_with_fallback เพื่อรักษา fallback logic และ metrics
- หากแก้ฟอร์ม/ชีต/คอลัมน์ข้อมูล ให้ตรวจสอบชื่อ field ให้ตรงกับคำอธิบายใน [README.md](../README.md) เพราะระบบเชื่อมต่อกับ Google Forms โดยตรง

## คำสั่งที่ใช้บ่อย
- เริ่ม backend: python backend/app.py
- รันเทสต์: python backend/test_practice_library.py
- รันเทสต์ chunking: python backend/test_chunking.py
- ถ้าต้อง deploy Apps Script ใช้ clasp push หรือทำแบบ manual deploy ตาม [README.md](../README.md)

## เมื่อแก้ไขโค้ด
- ถ้าเปลี่ยน logic ของ conversation flow หรือ state schema ให้เพิ่ม/ปรับ test ที่เกี่ยวข้องใน [backend/test_practice_library.py](../backend/test_practice_library.py) และ [backend/test_chunking.py](../backend/test_chunking.py)
- หลีกเลี่ยงการแก้ไขข้อความ system prompt หรือ response formatting โดยไม่เข้าใจผลกระทบต่อ UX ของ LINE
- ค่าความลับและ API key ควรอยู่ในไฟล์ .env ที่ root หรือในโฟลเดอร์ backend ตามที่ [backend/config.py](../backend/config.py) โหลดมา
