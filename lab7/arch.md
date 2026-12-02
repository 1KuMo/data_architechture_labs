note : I used AI to help me creating the ascii art of the labs workflow
```
SOURCES (donnees non fiables)
+--------------------------+        +---------------------------+
| DAEMON C LOCAL           |        | API DISTANTE              |
| sensor_daemon.c          |        | mock_chaos_api.py :8088   |
| bin/sensor_daemon        |        | Bearer b1-token           |
+------------+-------------+        +-------------+-------------+
             |  stdout/stderr                     | HTTP brut
             v                                   v
      logs/daemon.out/err                  api_harvester.py
             |                                   |
             v                                   v
    data/raw/daemon_burst.csv         data/raw/harvested_api.json
             |                                   |
    data/raw/raw_telemetry.csv                   |
             +---------------+-------------------+
                             |
======= TRUST BOUNDARY 1 : raw bytes -> donnees validees =======
                             v
                    src/quality_gate.py
                    validate_record()
                     /              \
                    v                v
      data/clean/clean_records.jsonl   data/quarantine/rejected.jsonl
      (valide)                         (error_code + line_number)

======= TRUST BOUNDARY 2 : donnees validees -> stockage =======
                             v
                    src/db_loader.py
              BEGIN IMMEDIATE ... COMMIT
                             v
                    data/telemetry.db
      devices | telemetry_readings | ingestion_runs
      CHECK / FOREIGN KEY / UNIQUE / WAL
                             v
                    sql/analytics.sql
```

## Failure domains / backpressure

+------------------+----------------------------------------------+
| PANNE            | BARRIERE                                      |
+------------------+----------------------------------------------+
| mémoire du C     | ulimit -v 16384 ; malloc NULL -> exit 137     |
| API 429          | Retry-After: 2 respecté                       |
| API 503          | backoff + jitter, 4 essais max                |
| JSON corrompu    | loggé puis retry strict=1                     |
| ligne invalide   | quarantaine ; >25% -> circuit breaker exit 5  |
| verrou SQLite    | WAL + transaction + INSERT OR IGNORE          |
+------------------+----------------------------------------------+