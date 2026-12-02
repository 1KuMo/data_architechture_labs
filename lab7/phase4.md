PHASE 4

4.1 schema

I made `sql/schema.sql` with the 3 tables and the two pragma. `devices` have `device_id` primary key, `device_type` check on `SENSOR_CSV` / `ESP32_API`, `location` and `first_seen_utc`. `telemetry_readings` have `record_hash` unique, a foreign key on `devices` with `ON DELETE RESTRICT`, and check on temp, humidity and status. `ingestion_runs` track every load. And I create the composite index `idx_readings_device_time` on `(device_id, timestamp_utc)`.

4.2 loader

`src/db_loader.py` read `data/clean/clean_records.jsonl`, apply the schema, then open one explicit transaction with `BEGIN IMMEDIATE`. It create or update the devices first (because of the foreign key), then it insert the readings with `INSERT OR IGNORE` on `record_hash`. At the end it write one line in `ingestion_runs` and `COMMIT`. If there is an error it `ROLLBACK`.

```
[toadmini@toadmini lab7]$ python3 src/db_loader.py
records_read=768
records_inserted=768
devices=16
telemetry_readings=768
db=.../data/telemetry.db
[toadmini@toadmini lab7]$ python3 src/db_loader.py
records_read=768
records_inserted=0
devices=16
telemetry_readings=768
db=.../data/telemetry.db
```

The second run insert 0 new readings, so the loader is idempotent. The `ingestion_runs` table have 2 lines :

```
run_id  rows_read  rows_inserted  rows_quarantined  exit_status
1       768        768            29                OK
2       768        0              29                OK
```

4.3 analytics

`sql/analytics.sql` contain 4 single queries, no python post-processing :

1. anomaly rate by device : count of readings, count of WARN/ERR, percentage non-OK, ordered desc.
2. thermal spike : `LAG()` partition by device order by timestamp, and filter `temp_c - previous_temp > 4.0`.
3. 15 minute bucket : `strftime` to make the UTC bucket, then MIN / AVG / MAX temp per device type.
4. ingestion audit : join `ingestion_runs` with the count of `telemetry_readings` and show the discrepancy.

Small extract of the result :

```
S-02  SENSOR_CSV  54  24  44.44
S-08  SENSOR_CSV  48  18  37.5
...

S-01  2026-11-27T08:19:00Z  19.2  2026-11-27T08:29:30Z  24.8  5.6
S-04  2026-11-27T08:19:30Z  18.6  2026-11-27T08:21:30Z  27.8  9.2
...

ESP32_API   2026-11-27T08:00:00Z  23.7  24.48  25.5
SENSOR_CSV  2026-11-27T08:00:00Z  18.7  23.23  28.3
...

clean_records.jsonl  768  768  0
```

The discrepancy is 0, so the rows reported by the loader match the rows really in the table.

Final verification

I also made `run_pipeline.sh` at the lab7 root. It check the phase 1 artifacts, then it run phase 2, 3 and 4 in order, and it stop if a step return a non zero code. At the end it print the audit of the database.

```
[toadmini@toadmini lab7]$ ./run_pipeline.sh
...
=== final audit ===
devices|16
readings|768
runs|2
pipeline done
```
