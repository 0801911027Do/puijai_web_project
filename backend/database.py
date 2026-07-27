import os
import json
import sqlite3
import firebase_admin
from firebase_admin import credentials, firestore
from config import BASE_DIR, FIRESTORE_ENABLED, FIRESTORE_DATABASE_ID, SESSIONS_DB_PATH

# Initialize Firestore
USE_FIREBASE = False
db = None

if FIRESTORE_ENABLED:
    try:
        service_account_path = BASE_DIR / 'serviceAccountKey.json'
        if service_account_path.exists():
            cred = credentials.Certificate(str(service_account_path))
            if not firebase_admin._apps:
                firebase_admin.initialize_app(cred)
            
            db_id = FIRESTORE_DATABASE_ID if FIRESTORE_DATABASE_ID and FIRESTORE_DATABASE_ID.lower() not in ['default', '(default)'] else None
            try:
                db = firestore.client(database_id=db_id) if db_id else firestore.client()
                # pyrefly: ignore [missing-attribute]
                db.collection('puijai_users').document('test_connection').get()
                USE_FIREBASE = True
                print(f"🔥 เชื่อมต่อ Firebase Firestore สำเร็จ!")
            except Exception as db_err:
                err_str = str(db_err)
                if "404" in err_str or "does not exist" in err_str:
                    print("⚠️ ฐานข้อมูล Firestore ยังไม่ได้ถูกกดสร้างใน Firebase Console (Project: puijai-database)")
                    print("👉 สามารถกดสร้างได้ที่: https://console.firebase.google.com/u/0/project/puijai-database/firestore")
                    print("📁 ระบบจะสลับไปใช้ฐานข้อมูลสำรอง SQLite (sessions.db) อัตโนมัติ เพื่อให้เว็บบอทใช้งานได้ตามปกติ")
                    USE_FIREBASE = False
                    db = None
                else:
                    raise db_err
        else:
            print("⚠️ ไม่พบไฟล์ serviceAccountKey.json; สลับไปใช้ฐานข้อมูล SQLite (sessions.db)")
    except Exception as e:
        print(f"⚠️ โหลด/เชื่อมต่อ Firebase ไม่สำเร็จ ({e}); สลับไปใช้ฐานข้อมูล SQLite (sessions.db)")

class FirebaseSessionStore:
    def __init__(self, db):
        self.db = db
    def get(self, user_id):
        # pyrefly: ignore [missing-attribute]
        doc = self.db.collection('puijai_users').document(user_id).get()
        return doc.to_dict() if doc.exists else None
    def set(self, user_id, state_data):
        # pyrefly: ignore [missing-attribute]
        self.db.collection('puijai_users').document(user_id).set(state_data)
    def list_all(self):
        # pyrefly: ignore [missing-attribute]
        docs = self.db.collection('puijai_users').stream()
        return {doc.id: doc.to_dict() for doc in docs}

class SQLiteSessionStore:
    def __init__(self, db_path):
        self.db_path = db_path
        self._init_db()
    def _init_db(self):
        with sqlite3.connect(self.db_path, timeout=10.0) as conn:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS user_states (
                    user_id TEXT PRIMARY KEY,
                    state_json TEXT
                )
            """)
            conn.commit()
            try:
                cursor = conn.cursor()
                cursor.execute("SELECT user_id, state_json FROM user_states")
                rows = cursor.fetchall()
                for uid, sj in rows:
                    if sj and "claimed_by" in sj:
                        try:
                            d = json.loads(sj)
                            if d.get("claimed_by"):
                                d["claimed_by"] = None
                                conn.execute("UPDATE user_states SET state_json = ? WHERE user_id = ?", (json.dumps(d, ensure_ascii=False), uid))
                        except Exception:
                            pass
                conn.commit()
            except Exception:
                pass
    def get(self, user_id):
        with sqlite3.connect(self.db_path, timeout=10.0) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT state_json FROM user_states WHERE user_id = ?", (user_id,))
            row = cursor.fetchone()
            return json.loads(row[0]) if row else None
    def set(self, user_id, state_data):
        with sqlite3.connect(self.db_path, timeout=10.0) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO user_states (user_id, state_json) VALUES (?, ?)",
                (user_id, json.dumps(state_data, ensure_ascii=False))
            )
            conn.commit()
    def list_all(self):
        with sqlite3.connect(self.db_path, timeout=10.0) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT user_id, state_json FROM user_states")
            rows = cursor.fetchall()
            return {row[0]: json.loads(row[1]) for row in rows}

redis_client = None
try:
    import redis
    REDIS_URL = os.getenv('REDIS_URL')
    if REDIS_URL:
        redis_client = redis.from_url(REDIS_URL)
except Exception:
    pass

class RedisSessionStore:
    def __init__(self, client):
        self.client = client
    def get(self, user_id):
        data = self.client.get(f"puijai:user:{user_id}")
        return json.loads(data) if data else None
    def set(self, user_id, state_data):
        self.client.set(f"puijai:user:{user_id}", json.dumps(state_data, ensure_ascii=False))
    def list_all(self):
        keys = self.client.keys("puijai:user:*")
        res = {}
        for k in keys:
            uid = k.decode('utf-8').split(':')[-1]
            data = self.client.get(k)
            if data:
                res[uid] = json.loads(data)
        return res

# Try initializing Oracle Autonomous DB Store if configured
oracle_store = None
try:
    from oracle_db import get_oracle_store_if_available
    oracle_store = get_oracle_store_if_available()
except Exception as _e:
    pass

# Initialize the appropriate store
if oracle_store:
    session_store = oracle_store
    print("🏛️ Using Oracle Autonomous Database Free for Session Store")
elif USE_FIREBASE and db:
    session_store = FirebaseSessionStore(db)
    print("🔥 Using Firebase Firestore for Session Store")
elif redis_client:
    session_store = RedisSessionStore(redis_client)
    print("🚀 Using Redis for Session Store")
else:
    session_store = SQLiteSessionStore(SESSIONS_DB_PATH)
    print(f"📦 Using SQLite for Session Store at {SESSIONS_DB_PATH}")

