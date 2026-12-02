#!/usr/bin/env python3
'''
NOTE /
I used AI to help me improve the readability of my notes and my code.
I also used AI to improve my code and to accelerate my work.
'''
import argparse
import json
import sqlite3
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
DEFAULT_CLEAN = BASE / "data/clean/clean_records.jsonl"
DEFAULT_QUARANTINE = BASE / "data/quarantine/rejected.jsonl"
DEFAULT_DB = BASE / "data/telemetry.db"
DEFAULT_SCHEMA = BASE / "sql/schema.sql"


def location_for(source_type):
    # simple : les esp32 sont a paris, le reste en local
    if source_type == "ESP32_API":
        return "paris"
    return "local"


def load_records(path):
    records = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    return records


def count_lines(path):
    if not path.exists():
        return 0
    with open(path, encoding="utf-8") as f:
        return sum(1 for line in f if line.strip())


def main():
    parser = argparse.ArgumentParser(description="Load clean records into SQLite")
    parser.add_argument("--clean", default=str(DEFAULT_CLEAN))
    parser.add_argument("--quarantine", default=str(DEFAULT_QUARANTINE))
    parser.add_argument("--db", default=str(DEFAULT_DB))
    parser.add_argument("--schema", default=str(DEFAULT_SCHEMA))
    args = parser.parse_args()

    clean_path = Path(args.clean)
    db_path = Path(args.db)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    records = load_records(clean_path)
    schema_sql = Path(args.schema).read_text(encoding="utf-8")

    conn = sqlite3.connect(str(db_path), isolation_level=None)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(schema_sql)

    inserted = 0
    try:
        # une seule transaction explicite pour tout le lot
        conn.execute("BEGIN IMMEDIATE")

        # je cree / met a jour les devices avant les readings (FK)
        devices = {}
        for record in records:
            device_id = record["device_id"]
            seen = record["timestamp_utc"]
            if device_id not in devices:
                devices[device_id] = {
                    "device_type": record["source_type"],
                    "location": location_for(record["source_type"]),
                    "first_seen_utc": seen,
                }
            elif seen < devices[device_id]["first_seen_utc"]:
                devices[device_id]["first_seen_utc"] = seen

        for device_id, info in devices.items():
            conn.execute(
                """
                INSERT INTO devices (device_id, device_type, location, first_seen_utc)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(device_id) DO UPDATE SET
                    first_seen_utc = CASE
                        WHEN excluded.first_seen_utc < devices.first_seen_utc
                        THEN excluded.first_seen_utc
                        ELSE devices.first_seen_utc
                    END
                """,
                (device_id, info["device_type"], info["location"], info["first_seen_utc"]),
            )

        # INSERT OR IGNORE sur record_hash -> idempotent
        for record in records:
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO telemetry_readings
                    (record_hash, device_id, timestamp_utc, temp_c, humidity_pct, status)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    record["record_hash"],
                    record["device_id"],
                    record["timestamp_utc"],
                    record["temp_c"],
                    record["humidity_pct"],
                    record["status"],
                ),
            )
            inserted += cursor.rowcount

        conn.execute(
            """
            INSERT INTO ingestion_runs
                (started_at_utc, source_file, rows_read, rows_inserted,
                 rows_quarantined, exit_status)
            VALUES (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'), ?, ?, ?, ?, ?)
            """,
            (
                clean_path.name,
                len(records),
                inserted,
                count_lines(Path(args.quarantine)),
                "OK",
            ),
        )

        conn.execute("COMMIT")
    except Exception as error:
        conn.execute("ROLLBACK")
        print(f"LOAD FAILED: {error}")
        conn.close()
        return 1

    total = conn.execute("SELECT COUNT(*) FROM telemetry_readings").fetchone()[0]
    devices_total = conn.execute("SELECT COUNT(*) FROM devices").fetchone()[0]
    conn.close()

    print(f"records_read={len(records)}")
    print(f"records_inserted={inserted}")
    print(f"devices={devices_total}")
    print(f"telemetry_readings={total}")
    print(f"db={db_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
