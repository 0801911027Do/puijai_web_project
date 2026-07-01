import os
os.environ['FIRESTORE_ENABLED'] = 'false'
import time
import app

def find_all_text(contents):
    texts = []
    if not contents:
        return texts
    if hasattr(contents, 'text') and contents.text:
        texts.append(contents.text)
    if hasattr(contents, 'contents') and contents.contents:
        for c in contents.contents:
            texts.extend(find_all_text(c))
    elif isinstance(contents, dict):
        if 'text' in contents and contents['text']:
            texts.append(contents['text'])
        if 'contents' in contents:
            for c in contents['contents']:
                texts.extend(find_all_text(c))
    elif isinstance(contents, list):
        for c in contents:
            texts.extend(find_all_text(c))
    return texts

class MockLineAPI:
    def reply_message(self, reply_message_request, *args, **kwargs):
        reply_token = reply_message_request.reply_token
        messages = reply_message_request.messages
        for m in messages:
            if hasattr(m, 'alt_text'):
                print(f"[MOCK reply_message] {reply_token} Flex: {m.alt_text}")
                if hasattr(m, 'contents'):
                    if hasattr(m.contents, 'header'):
                        print(f"  -> Header Subtitle: {find_all_text(m.contents.header)}")
                    if hasattr(m.contents, 'body'):
                        print(f"  -> Body: {find_all_text(m.contents.body)}")
                    if hasattr(m.contents, 'footer'):
                        buttons = []
                        footer_contents = getattr(m.contents.footer, 'contents', [])
                        for c in footer_contents:
                            if hasattr(c, 'action') and hasattr(c.action, 'label'):
                                buttons.append(c.action.label)
                            elif hasattr(c, 'contents'):
                                for sub_c in c.contents:
                                    if hasattr(sub_c, 'action') and hasattr(sub_c.action, 'label'):
                                        buttons.append(sub_c.action.label)
                            elif isinstance(c, dict):
                                action = c.get('action') or {}
                                if action.get('label'):
                                    buttons.append(action.get('label'))
                        print(f"  -> Footer Buttons: {buttons}")
            else:
                print(f"[MOCK reply_message] {reply_token} Text: {getattr(m, 'text', str(m))}")

app.line_bot_api = MockLineAPI()

def mock_generate_content_with_fallback(client, contents, instruction, temperature=0.7):
    last_text = ""
    # Extract the user text from contents
    for msg in reversed(contents):
        if msg.get("role") == "user":
            last_text = msg.get("text", "")
            if not last_text and "parts" in msg:
                last_text = msg["parts"][0].get("text", "")
            break
            
    print(f"🔮 [MOCK generate_content] User text: '{last_text}'")
    
    class MockResponse:
        def __init__(self, text):
            self.text = text
            
    responses = {
        "ตกลง": "ยินดีค่ะ 😊 วันนี้มีเรื่องอะไรในใจอยากเล่าให้ปุยใจฟังไหมคะ 🌿",
        "สวัสดีจ้าปุยใจ วันนี้รู้สึกไม่ค่อยดีเท่าไหร่เลย": "ฟังดูเหมือนวันนี้มีเรื่องที่ทำให้รู้สึกไม่ค่อยสบายใจนะคะ 🌿",
        "มีเรื่องกดดันหลายอย่างเลยค่ะ ทั้งเรื่องเรียนและเรื่องเพื่อน": "ฟังดูเหมือนมีหลายเรื่องที่กำลังสร้างความกดดันให้คุณอยู่เลยนะคะ ทั้งเรื่องเรียนและเรื่องเพื่อน 🌿",
        "ใจสั่น นอนไม่หลับเลย คิดวกไปวนมาตลอดเวลา": "ฟังดูเหมือนมีเรื่องที่ทำให้ใจสั่น นอนไม่หลับ และความคิดก็วนอยู่ในหัวตลอดเลยนะคะ แล้วความรู้สึกเหล่านี้มันทำให้ร่างกายเรารู้สึกหนักหรือเกร็งตรงไหนบ้างไหมคะ 🌿",
        "ถ้าวัดเป็นคะแนนความหนักก็น่าจะประมาณ แปด คะแนนค่ะ": "ฟังดูเหมือนความรู้สึกหนักๆ นี้ค่อนข้างรุนแรงเลยนะคะ\n\nตอนนี้ปุยใจมีแบบฝึกหัดสั้นๆ ชื่อว่า 'พักจากประโยคในหัว' ที่อาจจะช่วยให้ใจเราได้ผ่อนคลายลงบ้าง คุณอยากลองทำไปพร้อมกับปุยใจไหมคะ 🌿",
        "ทำเสร็จแล้วค่ะ 🌿": "เป็นยังไงบ้างคะ หลังจากได้ลองทำแบบฝึกหัดแล้ว รู้สึกว่าใจเบาลงบ้างไหมคะ 🌿",
        "รู้สึกดีขึ้นนิดหน่อยแล้วค่ะ ขอบคุณมากนะ": "ดีใจที่ช่วยให้รู้สึกเบาลงได้บ้างนะคะ ก่อนนอนคืนนี้ ถ้าคุณสะดวก ปุยใจอยากชวนลองนึกถึง \"3 สิ่งดีๆ\" ที่เกิดขึ้นในวันนี้ดูไหมคะ ไม่จำเป็นต้องเป็นเรื่องใหญ่เลยค่ะ 😊"
    }
    
    reply = responses.get(last_text, "ดีใจที่ได้ยินนะคะ ปุยใจพร้อมรับฟังคุณเสมอค่ะ 🌿")
    return MockResponse(reply)

app.generate_content_with_fallback = mock_generate_content_with_fallback

def mock_extract_score_via_gemini(client, text):
    score = app.extract_score_from_thai(text)
    resistance_keywords = ["ไม่อยาก", "ไม่รู้", "ไม่ทำ", "ปฏิเสธ", "ข้าม", "ไม่บอก"]
    has_resistance = any(kw in text.lower() for kw in resistance_keywords)
    return score, has_resistance

def mock_classify_stress_care_track(client, history):
    return "ความตึงเครียดจากการเรียนหรือทำงาน"

def mock_check_user_safety(client, text="", image_bytes=None, image_mime=None, audio_bytes=None, audio_mime=None):
    return "SAFE"

app.extract_score_via_gemini = mock_extract_score_via_gemini
app.classify_stress_care_track = mock_classify_stress_care_track
app.check_user_safety = mock_check_user_safety

from linebot.v3.webhooks import TextMessageContent

class FakeMessage(TextMessageContent):
    _counter = 0
    def __init__(self, text, id=None):
        FakeMessage._counter += 1
        msg_id = id if id is not None else f"msg_{FakeMessage._counter}"
        super().__init__(id=msg_id, text=text, quoteToken="dummy_token")

class FakeSource:
    def __init__(self, user_id='U_test'):
        self.user_id = user_id

class FakeEvent:
    def __init__(self, user_id, text, reply_token='r_tok'):
        self.reply_token = reply_token
        self.source = FakeSource(user_id)
        self.message = FakeMessage(text)

def run_step(text):
    print(f"\n--- USER SENDS: '{text}' ---")
    e = FakeEvent('U_test', text)
    app.handle_message(e)
    time.sleep(0.5)

if not hasattr(app, 'handle_message'):
    print('handle_message not available in app module')
else:
    # 1. Reset state
    run_step('/reset')
    
    # 2. Consent to start
    run_step('ตกลง')
    
    # 3. Start ST-5 Pre assessment
    run_step('เริ่มทำแบบประเมินความเครียด (ก่อนเริ่ม) 📝')
    
    # 4. Answer the 5 questions
    run_step('ข้อ 1: เป็นบางครั้ง (1 คะแนน)')
    run_step('ข้อ 2: เป็นบ่อยครั้ง (2 คะแนน)')
    run_step('ข้อ 3: เป็นบางครั้ง (1 คะแนน)')
    run_step('ข้อ 4: แทบไม่มี (0 คะแนน)')
    run_step('ข้อ 5: เป็นประจำ (3 คะแนน)')
    
    # Try duplicate answer submission (should be rejected/ignored by state machine)
    print("\n--- TEST DUPLICATE BUTTON CLICK ---")
    run_step('ข้อ 5: เป็นประจำ (3 คะแนน)')
    print("-----------------------------------\n")

    # 5. Confirm completion
    run_step('บันทึกผลการประเมินและคุยต่อ 🌿')
    
    # 6. Verify that subsequent chats are normal and state is updated
    state = app.get_user_state('U_test')
    print("\nState after ST-5 completion:")
    print(f"  Day: {state.get('day')}")
    print(f"  Intro Consent: {state.get('intro_consent')}")
    print(f"  ST-5 Pre Score: {state.get('st5_pre')}")
    
    # Turn 1
    run_step('สวัสดีจ้าปุยใจ วันนี้รู้สึกไม่ค่อยดีเท่าไหร่เลย')
    
    # Turn 2
    run_step('มีเรื่องกดดันหลายอย่างเลยค่ะ ทั้งเรื่องเรียนและเรื่องเพื่อน')
    
    # Turn 3
    run_step('ใจสั่น นอนไม่หลับเลย คิดวกไปวนมาตลอดเวลา')
    
    # Turn 4 (Provide a score of 8 using Thai word "แปด" to test parser)
    run_step('ถ้าวัดเป็นคะแนนความหนักก็น่าจะประมาณ แปด คะแนนค่ะ')
    
    # Turn 5 (User performs breathing exercise)
    run_step('ทำเสร็จแล้วค่ะ 🌿 [ID: breathe_done_6]')
    
    # Try duplicate breathing completion click (should be rejected)
    print("\n--- TEST DUPLICATE BREATHING CLICK ---")
    run_step('ทำเสร็จแล้วค่ะ 🌿 [ID: breathe_done_6]')
    print("--------------------------------------\n")

    # Turn 6 (Click feedback button on the card)
    run_step('[ระบบ: Feedback 👍 ดี] [ID: breathe_feed_6]')
    
    # Try duplicate feedback click (should be rejected)
    print("\n--- TEST DUPLICATE FEEDBACK CLICK ---")
    run_step('[ระบบ: Feedback 👍 ดี] [ID: breathe_feed_6]')
    print("-------------------------------------\n")

    # Test specific score response flow by forcing waiting_for_score = True
    print("\n--- TEST DETERMINISTIC SCORE RESPONSE (10) ---")
    st = app.get_user_state('U_test')
    st["waiting_for_score"] = True
    st["tr01_shown"] = False
    app.save_db('U_test', st)
    run_step('10')
    print("----------------------------------------------\n")

    # Let's test the report generation locally by calling the route function
    print("\n--- TEST /export_report ROUTE ---")
    with app.app.test_client() as test_client:
        response = test_client.get('/export_report?user_id=U_test')
        print(f"Report Response Code: {response.status_code}")
        # Verify content includes user_id and day
        has_user = "U_test" in response.get_data(as_text=True)
        has_day = "Day" in response.get_data(as_text=True)
        print(f"Report contains user_id: {has_user}")
        print(f"Report contains Day info: {has_day}")
        
    print('\nTest finished')
    import sys
    sys.stdout.flush()
    sys.stderr.flush()
    import os
    os._exit(0)
