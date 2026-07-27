"""
Oracle Autonomous AI Database Free Client & Session Store for Puijai Web Project.
Provides high-performance connectivity via `oracledb` Python driver.
"""

import os
import json
import logging

logger = logging.getLogger(__name__)

# Check if python-oracledb is installed
try:
    # pyrefly: ignore [missing-import]
    import oracledb
    ORACLEDB_AVAILABLE = True
except ImportError:
    oracledb = None
    ORACLEDB_AVAILABLE = False
    logger.warning("⚠️ `oracledb` library not found. Install via: pip install oracledb")


class OracleSessionStore:
    """
    Session store implementation using Oracle Autonomous Database Free (ATP/ADW).
    Manages user state serialization into CLOB/JSON in Oracle DB.
    """
    def __init__(self, user=None, password=None, dsn=None, wallet_location=None, wallet_password=None):
        if not ORACLEDB_AVAILABLE:
            raise RuntimeError("`oracledb` package is required to use OracleSessionStore.")
        
        self.user = user or os.getenv("ORACLE_DB_USER", "PUIJAI_APP")
        self.password = password or os.getenv("ORACLE_DB_PASSWORD", "PuijaiUser2026!")
        self.dsn = dsn or os.getenv("ORACLE_DB_DSN", "localhost:1521/MYATP_low_tls")
        self.wallet_location = wallet_location or os.getenv("ORACLE_WALLET_DIR")
        self.wallet_password = wallet_password or os.getenv("ORACLE_WALLET_PASSWORD")
        
        self._test_connection()

    def _get_connection(self):
        """Establish a connection using thin mode or wallet mode."""
        connect_args = {
            "user": self.user,
            "password": self.password,
            "dsn": self.dsn
        }
        if self.wallet_location and os.path.exists(self.wallet_location):
            connect_args["config_dir"] = self.wallet_location
            connect_args["wallet_location"] = self.wallet_location
            if self.wallet_password:
                connect_args["wallet_password"] = self.wallet_password

        # pyrefly: ignore [missing-attribute]
        return oracledb.connect(**connect_args)

    def _test_connection(self):
        """Verify DB connection and ensure target table exists."""
        with self._get_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute("SELECT 1 FROM DUAL")
                row = cursor.fetchone()
                if not row or row[0] != 1:
                    raise RuntimeError("Failed to verify Oracle DB connection.")
                
                # Check / create table if needed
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

    def get(self, user_id: str):
        """Fetch user state dict by user_id."""
        try:
            with self._get_connection() as conn:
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
        except Exception as e:
            logger.error(f"Error fetching session for {user_id} from Oracle DB: {e}")
            return None

    def set(self, user_id: str, state_data: dict):
        """Insert or update user state data."""
        state_json = json.dumps(state_data, ensure_ascii=False)
        try:
            with self._get_connection() as conn:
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
        except Exception as e:
            logger.error(f"Error saving session for {user_id} to Oracle DB: {e}")

    def list_all(self):
        """List all stored user states."""
        res = {}
        try:
            with self._get_connection() as conn:
                with conn.cursor() as cursor:
                    cursor.execute("SELECT USER_ID, STATE_JSON FROM USER_STATES")
                    for user_id, clob_val in cursor.fetchall():
                        if hasattr(clob_val, 'read'):
                            clob_val = clob_val.read()
                        if clob_val:
                            res[user_id] = json.loads(clob_val)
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
