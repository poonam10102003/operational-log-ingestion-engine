from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
import time

LOG_FILE = Path("raw_operations.log")
SCHEMA_FILE = Path("schema.sql")
DB_FILE = Path("operations.db")
QUARANTINE_FILE = Path("quarantined_records.json")
SUMMARY_FILE = Path("log_kpi_summary.json")

# Matches OpenStack log prefix: <filename> <date> <time> <pid> <level> <service> [<ctx>] <body>
LINE_RE = re.compile(
    r"^(?P<file>\S+)\s+"
    r"(?P<date>\d{4}-\d{2}-\d{2})\s+"
    r"(?P<time>\d{2}:\d{2}:\d{2}(?:\.\d+)?)\s+"
    r"(?P<pid>\d+)\s+"
    r"(?P<lvl>[A-Z]+)\s+"
    r"(?P<svc>[^\s\[]+)\s+"
    r"\[(?P<ctx>[^\]]*)\]\s*"
    r"(?P<body>.*)$"
)
REQ_RE = re.compile(r"\b(req-[a-f0-9-]+)\b", re.I)
STATUS_RE = re.compile(r"\bstatus:\s*([^\s]+)", re.I)
TIME_RE = re.compile(r"\btime:\s*([^\s]+)", re.I)
ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def to_iso_utc(date_part, time_part):
    ts = f"{date_part}T{time_part.split('.')[0]}Z"
    if not ISO_RE.match(ts):
        raise ValueError("bad timestamp")
    datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ")
    return ts


def validate_line(raw_line, seen_ids):
    m = LINE_RE.match(raw_line)
    if not m:
        return "BAD", "MALFORMED_LOG_STRUCTURE"

    data = m.groupdict()
    svc = data["svc"].strip()
    if not svc:
        return "BAD", "MISSING_REQUIRED_FIELD:service_name"

    req_match = REQ_RE.search(data["ctx"])
    if not req_match:
        return "BAD", "MISSING_REQUIRED_FIELD:trace_id"
    trace_id = req_match.group(1)

    try:
        ts = to_iso_utc(data["date"], data["time"])
    except ValueError:
        return "BAD", "INVALID_TIMESTAMP_FORMAT"

    body = data["body"].strip()
    st_match = STATUS_RE.search(body)
    tm_match = TIME_RE.search(body)
    if not st_match or not tm_match:
        return "BAD", "MISSING_HTTP_TELEMETRY:status_or_latency"

    raw_status, raw_time = st_match.group(1), tm_match.group(1)
    try:
        status = int(raw_status)
        if not 100 <= status <= 599:
            return "BAD", f"OUT_OF_RANGE_HTTP_STATUS:{status}"
    except ValueError:
        return "BAD", f"NON_NUMERIC_HTTP_STATUS:{raw_status}"

    try:
        sec = float(raw_time)
        if sec < 0:
            return "BAD", f"NEGATIVE_LATENCY:{sec}"
        lat_ms = int(round(sec * 1000))
    except ValueError:
        return "BAD", f"NON_NUMERIC_LATENCY:{raw_time}"

    if trace_id in seen_ids:
        return "DUP", trace_id
    seen_ids.add(trace_id)

    sla_breach = 1 if (lat_ms > 1000 or status >= 500) else 0
    row = (trace_id, ts, svc, "prod", data["lvl"].strip(), status, lat_ms, sla_breach, body[:250])
    return "OK", row


def run():
    t0 = time.perf_counter()
    if not LOG_FILE.exists():
        raise FileNotFoundError(f"Missing {LOG_FILE}. Run fetch_real_logs.py first.")

    valid_rows = []
    bad_json = []
    bad_db = []
    reasons = Counter()
    seen_ids = set()
    dups = 0
    total = 0
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    with LOG_FILE.open("r", encoding="utf-8", errors="replace") as fh:
        for idx, line in enumerate(fh, start=1):
            text = line.strip()
            if not text:
                continue
            total += 1
            tag, val = validate_line(text, seen_ids)
            if tag == "OK":
                valid_rows.append(val)
            elif tag == "DUP":
                dups += 1
            else:
                reasons[val] += 1
                bad_json.append({"line_number": idx, "failure_reason": val, "raw_line": text})
                bad_db.append((idx, text, val, now_utc))

    if DB_FILE.exists():
        DB_FILE.unlink()

    conn = sqlite3.connect(DB_FILE)
    try:
        conn.executescript(SCHEMA_FILE.read_text(encoding="utf-8"))
        conn.executemany(
            """
            INSERT INTO service_logs (
                trace_id, event_timestamp, service_name, environment,
                log_level, status_code, latency_ms, is_sla_breach, message
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            valid_rows,
        )
        conn.executemany(
            "INSERT INTO quarantine_audit (line_number, raw_line, failure_reason, ingested_at) VALUES (?, ?, ?, ?)",
            bad_db,
        )
        conn.commit()

        cur = conn.cursor()
        cur.execute(
            """
            WITH service_metrics AS (
                SELECT
                    service_name,
                    COUNT(*) AS total_requests,
                    ROUND(AVG(latency_ms), 2) AS avg_latency_ms,
                    MAX(latency_ms) AS max_latency_ms,
                    SUM(is_sla_breach) AS sla_breach_count,
                    SUM(CASE WHEN status_code >= 400 THEN 1 ELSE 0 END) AS error_count,
                    ROUND(100.0 * SUM(CASE WHEN status_code >= 400 THEN 1 ELSE 0 END) / COUNT(*), 2) AS error_rate_pct
                FROM service_logs
                GROUP BY service_name
            )
            SELECT
                service_name, total_requests, avg_latency_ms, max_latency_ms,
                sla_breach_count, error_count, error_rate_pct,
                RANK() OVER (ORDER BY avg_latency_ms DESC) AS latency_rank
            FROM service_metrics
            ORDER BY avg_latency_ms DESC;
            """
        )
        svc_stats = [
            {
                "service_name": r[0],
                "total_requests": r[1],
                "avg_latency_ms": r[2],
                "max_latency_ms": r[3],
                "sla_breach_count": r[4],
                "error_count": r[5],
                "error_rate_pct": r[6],
                "latency_rank": r[7],
            }
            for r in cur.fetchall()
        ]

        cur.execute("SELECT COUNT(*), ROUND(AVG(latency_ms), 2), MAX(latency_ms), SUM(is_sla_breach) FROM service_logs;")
        overall = cur.fetchone()
    finally:
        conn.close()

    QUARANTINE_FILE.write_text(
        json.dumps(
            {"total_quarantined": len(bad_json), "failure_breakdown": dict(reasons), "records": bad_json},
            indent=2,
        ),
        encoding="utf-8",
    )

    runtime = round(time.perf_counter() - t0, 4)
    summary = {
        "dataset_source": "LogPAI Loghub - OpenStack_2k.log",
        "ingestion_metrics": {
            "raw_lines_parsed": total,
            "valid_records_loaded": len(valid_rows),
            "quarantined_records": len(bad_json),
            "duplicate_traces_dropped": dups,
            "quarantine_rate_pct": round(100.0 * len(bad_json) / max(total, 1), 2),
        },
        "quarantine_failure_breakdown": dict(reasons),
        "sla_and_latency_diagnostics": {
            "overall_avg_latency_ms": overall[1] or 0,
            "overall_max_latency_ms": overall[2] or 0,
            "total_sla_breaches": overall[3] or 0,
            "service_breakdown": svc_stats,
        },
        "execution_time_seconds": runtime,
    }
    SUMMARY_FILE.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print(f"Parsed {total:,} lines -> loaded {len(valid_rows):,} valid, quarantined {len(bad_json):,}, duplicates {dups:,} ({runtime:.4f}s)")
    print(f"Avg latency: {overall[1] or 0} ms | Max latency: {overall[2] or 0} ms | SLA breaches (>1000ms): {overall[3] or 0}")
    print("\nQuarantine reasons:")
    for reason, cnt in reasons.items():
        print(f"  {reason}: {cnt}")
    print("\nService breakdown:")
    for s in svc_stats:
        print(
            f"  #{s['latency_rank']} {s['service_name']} - "
            f"{s['total_requests']} reqs, avg {s['avg_latency_ms']}ms, max {s['max_latency_ms']}ms, "
            f"sla_breaches={s['sla_breach_count']}, err_rate={s['error_rate_pct']}%"
        )


if __name__ == "__main__":
    run()
