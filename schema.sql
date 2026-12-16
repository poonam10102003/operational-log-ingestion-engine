DROP TABLE IF EXISTS service_logs;
DROP TABLE IF EXISTS quarantine_audit;

CREATE TABLE service_logs (
    log_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    trace_id        TEXT    NOT NULL UNIQUE,
    event_timestamp TEXT    NOT NULL,
    service_name    TEXT    NOT NULL,
    environment     TEXT    NOT NULL DEFAULT 'prod',
    log_level       TEXT    NOT NULL,
    status_code     INTEGER NOT NULL CHECK (status_code BETWEEN 100 AND 599),
    latency_ms      INTEGER NOT NULL CHECK (latency_ms >= 0),
    is_sla_breach   INTEGER NOT NULL CHECK (is_sla_breach IN (0, 1)),
    message         TEXT    NOT NULL
);

CREATE INDEX idx_service_status ON service_logs (service_name, status_code);
CREATE INDEX idx_event_timestamp ON service_logs (event_timestamp);
CREATE INDEX idx_sla_breach ON service_logs (is_sla_breach);

CREATE TABLE quarantine_audit (
    quarantine_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    line_number     INTEGER NOT NULL,
    raw_line        TEXT    NOT NULL,
    failure_reason  TEXT    NOT NULL,
    ingested_at     TEXT    NOT NULL
);

CREATE INDEX idx_quarantine_reason ON quarantine_audit (failure_reason);
