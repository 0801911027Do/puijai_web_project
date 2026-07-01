import os, sys
from pathlib import Path
BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

from app import app

client = app.test_client()
response = client.post('/webhook', headers={'X-Line-Signature': 'invalid-signature'}, data='{}')
print('status', response.status_code)
print('data:', response.data.decode('utf-8'))
