# Automated Operational Log Ingestion & Schema Validation Engine

A Python and SQLite ETL utility that parses semi-structured production server logs, enforces strict schema and data-type checks before database insertion, isolates malformed or incomplete entries into a quarantine audit log, and runs SQL diagnostics to surface service latency and error rates.

Built using only the Python standard library (`sqlite3`, `re`, `json`, `datetime`, `collections`, `urllib`) with zero external dependencies.

---

## Why I Built This

Raw production log files rarely follow a single uniform format. In real cloud environments, HTTP request logs sit alongside internal background daemon tasks, state-change notices, and incomplete traces. Pushing raw logs directly into a database either crashes ingestion scripts on unexpected types or pollutes analytics tables with `NULL` values and duplicate retries.

This utility separates clean API telemetry from background noise at ingestion time so downstream SQL queries run reliably against normalized, indexed tables.

---

## Dataset

Tested on **35,000 real production log lines** (`OpenStack_2k.log`) from the public [LogPAI Loghub](https://github.com/logpai/loghub) benchmark repository, captured from OpenStack compute and metadata services (`nova.osapi_compute.wsgi.server`, `nova.metadata.wsgi.server`, and background `nova-compute` workers).

`fetch_real_logs.py` pulls the raw log file directly from the web with automatic mirror fallback and saves it locally as `raw_operations.log`.

---

## How the Pipeline Works

1. **Regex Extraction (`pipeline.py`):** Parses each line into timestamp, process ID, log level, service name, request context (`req-<uuid>`), and message payload.
2. **Schema & Domain Validation:** Every parsed line passes five checks before touching SQLite:
   - **Completeness:** Rejects lines missing a service name, `req-...` trace ID, HTTP status code, or response duration.
   - **Timestamp Normalization:** Converts timestamps into strict ISO-8601 UTC format (`YYYY-MM-DDTHH:MM:SSZ`) and verifies calendar validity.
   - **Type & Range Enforcement:** Confirms HTTP status codes are integers between `100` and `599` and converts response times into non-negative millisecond integers (`>= 0`).
   - **Deduplication:** Tracks `trace_id` values in memory and against a `UNIQUE` database constraint to drop duplicate retry entries.
   - **SLA Breach Tagging:** Flags records with `is_sla_breach = 1` when latency exceeds `1000 ms` or status code is `500+`.
3. **Quarantine & Persistence (`schema.sql`):**
   - Valid records batch-insert into `service_logs` inside `operations.db` using parameterized `executemany()` calls.
   - Rejected lines are written to both the `quarantine_audit` SQLite table and `quarantined_records.json` with exact line numbers and failure reasons.
4. **SQL Diagnostics (`diagnostic_queries.sql`):** Runs CTEs and `RANK()` / `ROW_NUMBER()` window functions to calculate per-service request volume, average/max latency, SLA breaches, and HTTP error rates, exporting the summary to `log_kpi_summary.json`.

---

## Repository Layout

```text
operational-log-ingestion-engine/
├── fetch_real_logs.py        # Downloads OpenStack_2k.log from Loghub mirrors
├── schema.sql                # Normalized SQLite schema (service_logs, quarantine_audit) and indexes
├── pipeline.py               # Main ETL parser, validator, batch loader, and KPI exporter
├── diagnostic_queries.sql    # Standalone CTE and window-function queries for latency/error analysis
├── raw_operations.log        # Input raw log capture (35,000 lines)
├── operations.db             # Generated SQLite database
├── quarantined_records.json  # Audit trail of all rejected lines and failure categories
├── log_kpi_summary.json      # Machine-readable summary of ingestion and SLA metrics
└── README.md

