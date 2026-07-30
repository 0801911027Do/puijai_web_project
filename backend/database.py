import json
import logging
import os
import sqlite3
from typing import Any, Dict, Optional

# pyrefly: ignore [missing-import]
import firebase_admin
# pyrefly: ignore [missing-import]
from firebase_admin import credentials, firestore

from config import BASE_DIR, FIRESTORE_DATABASE_ID, FIRESTORE_ENABLED, SESSIONS_DB_PATH

logger = logging.getLogger(__name__)

# Initialize Firestore
USE_FIREBASE: bool = False
db: Optional[Any] = None

if FIRESTORE_ENABLED:
    try:
        service_account_path = BASE_DIR / 'serviceAccountKey.json'
        if service_account_path.exists():
            cred = credentials.Certificate(str(service_account_path))
            if not firebase_admin._apps:
                firebase_admin.initialize_app(cred)
            
            db_id = (
                FIRESTORE_DATABASE_ID
                if FIRESTORE_DATABASE_ID and FIRESTORE_DATABASE_ID.lower() not in ['default', '(default)']
                else None
            )
            try:
                db = firestore.client(database_id=db_id) if db_id else firestore.client()
                # pyrefly: ignore [missing-attribute]
                db.collection('puijai_users').document('test_connection').get()
                USE_FIREBASE = True
                logger.info("Connected to Firebase Firestore successfully.")
            except Exception as db_err:
                err_str = str(db_err)
                if "404" in err_str or "does not exist" in err_str:
                    logger.info("Firestore database not initialized in console; falling back to SQLite.")
                    USE_FIREBASE = False
                    db = None
                else:
                    raise db_err
        else:
            logger.info("serviceAccountKey.json not found; using SQLite session store.")
    except Exception as e:
        logger.warning("Failed to initialize Firebase Firestore (%s); using SQLite fallback.", e)


class FirebaseSessionStore:
    """Firestore-backed session store with resilient exception handling."""

    def __init__(self, db_client: Any) -> None:
        self.db = db_client

    def get(self, user_id: str) -> Optional[Dict[str, Any]]:
        try:
            # pyrefly: ignore [missing-attribute]
            doc = self.db.collection('puijai_users').document(user_id).get()
            return doc.to_dict() if doc.exists else None
        except Exception as e:
            logger.warning("Firestore get() failed for %s: %s", user_id, e)
            return None

    def set(self, user_id: str, state_data: Dict[str, Any]) -> None:
        try:
            # pyrefly: ignore [missing-attribute]
            self.db.collection('puijai_users').document(user_id).set(state_data)
        except Exception as e:
            logger.warning("Firestore set() failed for %s: %s", user_id, e)

    def list_all(self) -> Dict[str, Dict[str, Any]]:
        try:
            # pyrefly: ignore [missing-attribute]
            docs = self.db.collection('puijai_users').stream()
            return {doc.id: doc.to_dict() for doc in docs}
        except Exception as e:
            logger.warning("Firestore list_all() failed: %s", e)
            return {}


import threading

class SQLiteSessionStore:
    """High-performance thread-safe SQLite-backed session store with connection reuse."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        self._local = threading.local()
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        if not hasattr(self._local, "conn") or self._local.conn is None:
            conn = sqlite3.connect(self.db_path, timeout=15.0, check_same_thread=False)
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA cache_size=-16000;")  # 16MB cache
            self._local.conn = conn
        return self._local.conn

    def _init_db(self) -> None:
        conn = self._get_connection()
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
                            conn.execute(
                                "UPDATE user_states SET state_json = ? WHERE user_id = ?",
                                (json.dumps(d, ensure_ascii=False), uid)
                            )
                    except Exception:
                        pass
            conn.commit()
        except Exception:
            pass

    def get(self, user_id: str) -> Optional[Dict[str, Any]]:
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT state_json FROM user_states WHERE user_id = ?", (user_id,))
        row = cursor.fetchone()
        return json.loads(row[0]) if row and row[0] else None

    def set(self, user_id: str, state_data: Dict[str, Any]) -> None:
        conn = self._get_connection()
        conn.execute(
            "INSERT OR REPLACE INTO user_states (user_id, state_json) VALUES (?, ?)",
            (user_id, json.dumps(state_data, ensure_ascii=False))
        )
        conn.commit()

    def list_all(self) -> Dict[str, Dict[str, Any]]:
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT user_id, state_json FROM user_states")
        rows = cursor.fetchall()
        return {row[0]: json.loads(row[1]) for row in rows if row[0] and row[1]}


redis_client: Optional[Any] = None
try:
    # pyrefly: ignore [missing-import]
    import redis
    REDIS_URL = os.getenv('REDIS_URL')
    if REDIS_URL:
        redis_client = redis.from_url(REDIS_URL)
except Exception:
    pass


class RedisSessionStore:
    """Redis key-value session store."""

    def __init__(self, client_inst: Any) -> None:
        self.client = client_inst

    def get(self, user_id: str) -> Optional[Dict[str, Any]]:
        data = self.client.get(f"puijai:user:{user_id}")
        return json.loads(data) if data else None

    def set(self, user_id: str, state_data: Dict[str, Any]) -> None:
        self.client.set(f"puijai:user:{user_id}", json.dumps(state_data, ensure_ascii=False))

    def list_all(self) -> Dict[str, Dict[str, Any]]:
        keys = self.client.keys("puijai:user:*")
        res = {}
        for k in keys:
            uid = k.decode('utf-8').split(':')[-1]
            data = self.client.get(k)
            if data:
                res[uid] = json.loads(data)
        return res


# Try initializing Oracle Autonomous DB Store if configured
oracle_store: Optional[Any] = None
try:
    from oracle_db import get_oracle_store_if_available
    oracle_store = get_oracle_store_if_available()
except Exception:
    pass

# Initialize the active session store dynamically
if oracle_store:
    session_store = oracle_store
    logger.info("Using Oracle Autonomous Database for Session Store")
elif USE_FIREBASE and db:
    session_store = FirebaseSessionStore(db)
    logger.info("Using Firebase Firestore for Session Store")
elif redis_client:
    session_store = RedisSessionStore(redis_client)
    logger.info("Using Redis for Session Store")
else:
    session_store = SQLiteSessionStore(SESSIONS_DB_PATH)
    logger.info("Using SQLite for Session Store at %s", SESSIONS_DB_PATH)


