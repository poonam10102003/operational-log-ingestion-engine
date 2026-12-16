WITH service_metrics AS (
    SELECT
        service_name,
        COUNT(*) AS total_requests,
        ROUND(AVG(latency_ms), 2) AS avg_latency_ms,
        MAX(latency_ms) AS max_latency_ms,
        SUM(is_sla_breach) AS sla_breach_count,
        SUM(CASE WHEN status_code >= 400 THEN 1 ELSE 0 END) AS error_count,
        ROUND(
            100.0 * SUM(CASE WHEN status_code >= 400 THEN 1 ELSE 0 END) / COUNT(*),
            2
        ) AS error_rate_pct
    FROM service_logs
    GROUP BY service_name
)
SELECT
    service_name,
    total_requests,
    avg_latency_ms,
    max_latency_ms,
    sla_breach_count,
    error_count,
    error_rate_pct,
    RANK() OVER (ORDER BY avg_latency_ms DESC) AS latency_rank
FROM service_metrics
ORDER BY avg_latency_ms DESC;

WITH status_breakdown AS (
    SELECT
        service_name,
        status_code,
        COUNT(*) AS occurrence_count,
        ROUND(AVG(latency_ms), 2) AS avg_latency_ms,
        ROW_NUMBER() OVER (
            PARTITION BY service_name
            ORDER BY COUNT(*) DESC
        ) AS rn
    FROM service_logs
    GROUP BY service_name, status_code
)
SELECT
    service_name,
    status_code,
    occurrence_count,
    avg_latency_ms
FROM status_breakdown
WHERE rn <= 3
ORDER BY service_name, occurrence_count DESC;
