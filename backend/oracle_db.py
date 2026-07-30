"""
Oracle Autonomous AI Database Free Client & Session Store for Puijai Web Project.
Provides high-performance connectivity via `oracledb` Python driver.
"""

import os
import json
import logging
from threading import Lock

logger = logging.getLogger(__name__)

# Check if python-oracledb is installed
try:
    # pyrefly: ignore [missing-import]
    import oracledb
    ORACLEDB_AVAILABLE = True
except ImportError:
    oracledb = None
    ORACLEDB_AVAILABLE = False
    logger.info("`oracledb` library not found. Using SQLite session store fallback.")


# Errors that indicate a dead/stale connection worth reconnecting for,
# as opposed to a genuine query/data error that would just repeat.
_RECONNECTABLE_ORACLE_CODES = {
    "DPY-4011",  # connection closed by ORA-instance
    "DPY-6005",  # cannot connect
    "DPY-1001",  # not connected
    "ORA-03113",  # end-of-file on communication channel
    "ORA-03114",  # not connected to ORACLE
    "ORA-25408",  # cannot safely replay call
}


def _is_reconnectable_error(exc: Exception) -> bool:
    msg = str(exc)
    return any(code in msg for code in _RECONNECTABLE_ORACLE_CODES)


class OracleSessionStore:
    """
    Session store implementation using Oracle Autonomous Database Free (ATP/ADW).
    Manages user state serialization into CLOB/JSON in Oracle DB.

    Uses an oracledb connection pool (instead of opening/closing a fresh
    connection per call) so many concurrent LINE webhook requests can be
    served without exhausting connections, and automatically rebuilds the
    pool if it detects the underlying connection has gone stale (e.g. after
    a network blip or idle-timeout from the Autonomous DB side).
    """
    def __init__(self, user=None, password=None, dsn=None, wallet_location=None,
                 wallet_password=None, pool_min=2, pool_max=10, pool_increment=1):
        if not ORACLEDB_AVAILABLE:
            raise RuntimeError("`oracledb` package is required to use OracleSessionStore.")

        self.user = user or os.getenv("ORACLE_DB_USER", "PUIJAI_APP")
        self.password = password or os.getenv("ORACLE_DB_PASSWORD", "PuijaiUser2026!")
        self.dsn = dsn or os.getenv("ORACLE_DB_DSN", "localhost:1521/MYATP_low_tls")
        self.wallet_location = wallet_location or os.getenv("ORACLE_WALLET_DIR")
        self.wallet_password = wallet_password or os.getenv("ORACLE_WALLET_PASSWORD")
        self.pool_min = pool_min
        self.pool_max = pool_max
        self.pool_increment = pool_increment

        self._pool_lock = Lock()
        self._pool = None
        self._create_pool()
        self._ensure_table()

    def _pool_connect_kwargs(self):
        kwargs = {
            "user": self.user,
            "password": self.password,
            "dsn": self.dsn,
            "min": self.pool_min,
            "max": self.pool_max,
            "increment": self.pool_increment,
            # Validate connections pulled from the pool so callers don't get
            # handed a connection Oracle already dropped server-side.
            "ping_interval": 60,
            "tcp_connect_timeout": 3.0,
        }
        if self.wallet_location and os.path.exists(self.wallet_location):
            kwargs["config_dir"] = self.wallet_location
            kwargs["wallet_location"] = self.wallet_location
            if self.wallet_password:
                kwargs["wallet_password"] = self.wallet_password
        return kwargs

    def _create_pool(self):
        """(Re)create the connection pool. Safe to call concurrently."""
        with self._pool_lock:
            old_pool = self._pool
            # pyrefly: ignore [missing-attribute]
            self._pool = oracledb.create_pool(**self._pool_connect_kwargs())
            if old_pool is not None:
                try:
                    old_pool.close(force=True)
                except Exception:
                    pass

    def _acquire(self):
        """Acquire a connection from the pool, transparently rebuilding the
        pool once if it turns out to be unusable (e.g. after a DB restart)."""
        try:
            # pyrefly: ignore [missing-attribute]
            return self._pool.acquire()
        except Exception as e:
            logger.warning(f"⚠️ Oracle pool acquire failed, recreating pool: {e}")
            self._create_pool()
            # pyrefly: ignore [missing-attribute]
            return self._pool.acquire()

    def _ensure_table(self):
        """Verify DB connection and ensure target table exists."""
        conn = self._acquire()
        try:
            with conn.cursor() as cursor:
                cursor.execute("SELECT 1 FROM DUAL")
                row = cursor.fetchone()
                if not row or row[0] != 1:
                    raise RuntimeError("Failed to verify Oracle DB connection.")

                cursor.execute("""
                    BEGIN
                        EXECUTE IMMEDIATE '
                            CREATE TABLE USER_STATES (
                                USER_ID VARCHAR2(255) PRIMARY KEY,
                                STATE_JSON CLOB,
                                UPDATED_AT TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                            )';
                    EXCEPTION
                        WHEN OTHERS THEN
                            IF SQLCODE != -955 THEN
                                RAISE;
                            END IF;
                    END;
                """)
                conn.commit()
        finally:
            # pyrefly: ignore [missing-attribute]
            self._pool.release(conn)

    def _run(self, fn, retries=1):
        """Run `fn(conn)` using a pooled connection, retrying once by
        rebuilding the pool if the failure looks like a stale connection."""
        last_exc = None
        for attempt in range(retries + 1):
            conn = self._acquire()
            try:
                return fn(conn)
            except Exception as e:
                last_exc = e
                if attempt < retries and _is_reconnectable_error(e):
                    logger.warning(f"⚠️ Oracle connection looked stale, reconnecting: {e}")
                    self._create_pool()
                    continue
                raise
            finally:
                try:
                    # pyrefly: ignore [missing-attribute]
                    self._pool.release(conn)
                except Exception:
                    pass
        if last_exc:
            raise last_exc

    def get(self, user_id: str):
        """Fetch user state dict by user_id."""
        try:
            def _do(conn):
                with conn.cursor() as cursor:
                    cursor.execute(
                        "SELECT STATE_JSON FROM USER_STATES WHERE USER_ID = :1",
                        [user_id]
                    )
                    row = cursor.fetchone()
                    if row and row[0]:
                        clob_val = row[0]
                        if hasattr(clob_val, 'read'):
                            clob_val = clob_val.read()
                        return json.loads(clob_val)
                    return None
            return self._run(_do)
        except Exception as e:
            logger.error(f"Error fetching session for {user_id} from Oracle DB: {e}")
            return None

    def set(self, user_id: str, state_data: dict):
        """Insert or update user state data."""
        state_json = json.dumps(state_data, ensure_ascii=False)
        try:
            def _do(conn):
                with conn.cursor() as cursor:
                    cursor.execute("""
                        MERGE INTO USER_STATES target
                        USING (SELECT :1 AS USER_ID, :2 AS STATE_JSON FROM DUAL) source
                        ON (target.USER_ID = source.USER_ID)
                        WHEN MATCHED THEN
                            UPDATE SET target.STATE_JSON = source.STATE_JSON, target.UPDATED_AT = CURRENT_TIMESTAMP
                        WHEN NOT MATCHED THEN
                            INSERT (USER_ID, STATE_JSON, UPDATED_AT)
                            VALUES (source.USER_ID, source.STATE_JSON, CURRENT_TIMESTAMP)
                    """, [user_id, state_json])
                    conn.commit()
            self._run(_do)
        except Exception as e:
            logger.error(f"Error saving session for {user_id} to Oracle DB: {e}")

    def list_all(self):
        """List all stored user states."""
        res = {}
        try:
            def _do(conn):
                out = {}
                with conn.cursor() as cursor:
                    cursor.execute("SELECT USER_ID, STATE_JSON FROM USER_STATES")
                    for user_id, clob_val in cursor.fetchall():
                        if hasattr(clob_val, 'read'):
                            clob_val = clob_val.read()
                        if clob_val:
                            out[user_id] = json.loads(clob_val)
                return out
            res = self._run(_do)
        except Exception as e:
            logger.error(f"Error listing sessions from Oracle DB: {e}")
        return res


def get_oracle_store_if_available():
    """Factory helper to instantiate OracleSessionStore if environment is configured."""
    if not ORACLEDB_AVAILABLE:
        return None
    
    oracle_enabled = os.getenv("ORACLE_DB_ENABLED", "false").lower() in ("true", "1", "yes")
    if not oracle_enabled:
        return None
    
    try:
        store = OracleSessionStore()
        print("🏛️ Oracle Autonomous Database Free Session Store Initialized Successfully!")
        return store
    except Exception as e:
        print(f"⚠️ Could not connect to Oracle Autonomous DB ({e}). Falling back.")
        return None
