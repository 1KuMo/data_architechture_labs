PHASE 3

3.1 quality gate

The function `validate_record(raw)` is pure : it take a dict and return `(ok, clean_record, error)`. It check the device id with regex `^S-[0-9]{2}$` for the csv and `^esp32-paris-[0-9]{2}$` for the api. The timestamp must be strict ISO UTC and between `2026-01-01T00:00:00Z` and now, so the `2099-01-01` line is rejected. Temp must be in `[-40, 85]`, humidity in `[0, 100]`, status in `OK/WARN/ERR`. The decimal comma like `"23,4"` is normalized to `23.4`. For dedup I compute a sha256 on `device_id | timestamp_utc | temp_c | humidity_pct`, so the 3 duplicated lines in the csv are skipped. Bad lines go to `data/quarantine/rejected.jsonl` with `quarantine_ts`, `source_file`, `line_number`, `error_code`, `error_detail` and `raw_payload`.

```
[toadmini@toadmini lab7]$ python3 src/quality_gate.py
raw_telemetry.csv: read=500 clean=482 rejected=15 duplicates=3 rejection=3.0%
daemon_burst.csv: read=200 clean=194 rejected=6 duplicates=0 rejection=3.0%
harvested_api.json: read=100 clean=92 rejected=8 duplicates=0 rejection=8.0%
TOTAL: read=800 clean=768 rejected=29 duplicates=3
[toadmini@toadmini lab7]$ echo $?
0
```

We can see the bad future timestamp in the quarantine :

```
{"quarantine_ts": "...", "source_file": "raw_telemetry.csv", "line_number": 459, "error_code": "FUTURE_TIMESTAMP", "error_detail": "timestamp_utc=2099-01-01T00:00:00Z", "raw_payload": "S-12,2099-01-01T00:00:00Z,22.0,48.0,OK"}
```

3.2 circuit breaker

For test the circuit breaker I made a small batch with 75% invalid lines (it's a temp file, not in the repo) :

```
[toadmini@toadmini lab7]$ python3 src/quality_gate.py /tmp/opencode/bad_batch.csv
bad_batch.csv: read=4 clean=1 rejected=3 duplicates=0 rejection=75.0%
TOTAL: read=4 clean=1 rejected=3 duplicates=0
DATA_QUALITY_CIRCUIT_OPEN: bad_batch.csv
[toadmini@toadmini lab7]$ echo $?
5
```

So when a file have more than 25% rejection, the gate stop the promotion and exit 5. Après le test je relance `python3 src/quality_gate.py` pour remettre les vrais fichiers dans `data/clean` et `data/quarantine`.
