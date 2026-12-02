-- 1. Anomaly rate by device
SELECT
    d.device_id,
    d.device_type,
    COUNT(*) AS total_readings,
    SUM(CASE WHEN t.status IN ('WARN', 'ERR') THEN 1 ELSE 0 END) AS non_ok,
    ROUND(
        100.0 * SUM(CASE WHEN t.status IN ('WARN', 'ERR') THEN 1 ELSE 0 END) / COUNT(*),
        2
    ) AS failure_rate_pct
FROM telemetry_readings t
JOIN devices d ON d.device_id = t.device_id
GROUP BY d.device_id, d.device_type
ORDER BY failure_rate_pct DESC;

-- 2. Thermal spikes using LAG (jump > +4.0 C)
WITH ordered AS (
    SELECT
        device_id,
        timestamp_utc,
        temp_c,
        LAG(temp_c) OVER (
            PARTITION BY device_id ORDER BY timestamp_utc
        ) AS previous_temp,
        LAG(timestamp_utc) OVER (
            PARTITION BY device_id ORDER BY timestamp_utc
        ) AS previous_ts
    FROM telemetry_readings
)
SELECT
    device_id,
    previous_ts,
    previous_temp,
    timestamp_utc,
    temp_c,
    ROUND(temp_c - previous_temp, 2) AS jump_c
FROM ordered
WHERE previous_temp IS NOT NULL
  AND temp_c - previous_temp > 4.0
ORDER BY device_id, timestamp_utc;

-- 3. 15-minute UTC buckets per device type
SELECT
    d.device_type,
    strftime('%Y-%m-%dT%H:', t.timestamp_utc)
        || printf('%02d', (CAST(strftime('%M', t.timestamp_utc) AS INTEGER) / 15) * 15)
        || ':00Z' AS bucket_utc,
    ROUND(MIN(t.temp_c), 2) AS min_temp,
    ROUND(AVG(t.temp_c), 2) AS avg_temp,
    ROUND(MAX(t.temp_c), 2) AS max_temp
FROM telemetry_readings t
JOIN devices d ON d.device_id = t.device_id
GROUP BY d.device_type, bucket_utc
ORDER BY d.device_type, bucket_utc;

-- 4. Ingestion audit trail (reported vs persisted)
SELECT
    r.source_file,
    SUM(r.rows_inserted) AS reported_rows,
    (SELECT COUNT(*) FROM telemetry_readings) AS persisted_rows,
    SUM(r.rows_inserted) - (SELECT COUNT(*) FROM telemetry_readings) AS discrepancy
FROM ingestion_runs r
GROUP BY r.source_file;
