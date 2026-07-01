import json
from app import app

client = app.test_client()
payload = {
    "text": "สวัสดีค่ะ ปุยใจ",
    "history": [],
    "day": 0,
    "intro_consent": False,
    "conversation_turns": 0
}
resp = client.post('/chat', json=payload)
print('STATUS', resp.status_code)
print(resp.data.decode())
import sys
sys.stdout.flush()
sys.stderr.flush()
import os
os._exit(0)
