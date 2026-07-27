-- ========================================================
-- Oracle Autonomous AI Database Free Initialization Script
-- Puijai Web Project Session & Application Storage
-- ========================================================

-- 1. Create Application User (Run as ADMIN)
-- Password requirement: 12-30 chars, uppercase, lowercase, numbers
CREATE USER PUIJAI_APP IDENTIFIED BY "PuijaiUser2026!" QUOTA UNLIMITED ON DATA;

-- 2. Grant Required Roles
GRANT CONNECT TO PUIJAI_APP;
GRANT CONSOLE_DEVELOPER TO PUIJAI_APP;
GRANT DWROLE TO PUIJAI_APP;
GRANT RESOURCE TO PUIJAI_APP;
GRANT CREATE TABLE TO PUIJAI_APP;
GRANT CREATE SESSION TO PUIJAI_APP;

-- 3. Enable ORDS REST API (Optional for Web Access)
BEGIN
    ORDS.ENABLE_SCHEMA(
        p_enabled => TRUE,
        p_schema => 'PUIJAI_APP',
        p_url_mapping_type => 'BASE_PATH',
        p_url_mapping_pattern => 'puijai_app',
        p_auto_rest_auth => TRUE
    );
    COMMIT;
END;
/

-- 4. Connect as PUIJAI_APP or run table creation under PUIJAI_APP schema:
CREATE TABLE PUIJAI_APP.USER_STATES (
    USER_ID VARCHAR2(255) PRIMARY KEY,
    STATE_JSON CLOB,
    CREATED_AT TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UPDATED_AT TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Index for timestamp sorting
CREATE INDEX PUIJAI_APP.IDX_USER_STATES_UPDATED ON PUIJAI_APP.USER_STATES(UPDATED_AT);

-- Table for Performance Metrics / Analytics
CREATE TABLE PUIJAI_APP.PERF_METRICS (
    ID NUMBER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    TIMESTAMP TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    REMOTE_ADDR VARCHAR2(100),
    PAYLOAD CLOB
);

COMMIT;
