#!/usr/bin/env python3
'''
NOTE /
I used AI to help me improve the readability of my notes and my code.
I also used AI to improve my code and to accelerate my work.
'''
import argparse
import csv
import hashlib
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
DEFAULT_FILES = [
    BASE / "data/raw/raw_telemetry.csv",
    BASE / "data/raw/daemon_burst.csv",
    BASE / "data/raw/harvested_api.json",
]
CLEAN_PATH = BASE / "data/clean/clean_records.jsonl"
QUARANTINE_PATH = BASE / "data/quarantine/rejected.jsonl"

DEVICE_CSV = re.compile(r"^S-[0-9]{2}$")
DEVICE_API = re.compile(r"^esp32-paris-[0-9]{2}$")
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
START_UTC = datetime(2026, 1, 1, tzinfo=timezone.utc)
HEADERS = {
    "sensor_id", "device_id", "timestamp", "timestamp_utc",
    "temp", "temp_c", "humidity", "humidity_pct", "status",
}


def error(code, detail):
    return {"error_code": code, "error_detail": detail}


def clean(value):
    # strip + virgule decimale seulement entre deux chiffres
    if not isinstance(value, str):
        return value
    return re.sub(r"(?<=\d),(?=\d)", ".", value.strip())


def number(value, name):
    if isinstance(value, bool) or value is None:
        return None, error("INVALID_NUMBER", f"{name}={value}")
    text = str(value).strip().lower()
    if text in ("", "n/a", "null", "none", "nan", "inf", "+inf", "-inf"):
        return None, error("INVALID_NUMBER", f"{name}={value}")
    try:
        result = float(text)
    except ValueError:
        return None, error("INVALID_NUMBER", f"{name}={value}")
    if not math.isfinite(result):
        return None, error("INVALID_NUMBER", f"{name}={value}")
    return result, None


def validate_record(raw):
    # pure function : pas d'ecriture, pas de lecture de fichier
    for field in ("source_type", "record_id", "device_id", "timestamp_utc",
                  "temp_c", "humidity_pct", "status"):
        if raw.get(field) is None or str(raw[field]).strip() == "":
            return False, None, error("MISSING_FIELD", f"missing {field}")

    device = str(raw["device_id"]).strip()
    pattern = DEVICE_API if raw["source_type"] == "ESP32_API" else DEVICE_CSV
    if not pattern.match(device):
        return False, None, error("INVALID_DEVICE_ID", f"device_id={device}")

    timestamp = str(raw["timestamp_utc"]).strip()
    if not TS_RE.match(timestamp):
        return False, None, error("INVALID_TIMESTAMP", f"timestamp_utc={timestamp}")
    try:
        moment = datetime.strptime(timestamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return False, None, error("INVALID_TIMESTAMP", f"timestamp_utc={timestamp}")
    if moment < START_UTC:
        return False, None, error("TIMESTAMP_TOO_OLD", f"timestamp_utc={timestamp}")
    if moment > datetime.now(timezone.utc):
        return False, None, error("FUTURE_TIMESTAMP", f"timestamp_utc={timestamp}")

    temp, err = number(raw["temp_c"], "temp_c")
    if err:
        return False, None, err
    if not -40.0 <= temp <= 85.0:
        return False, None, error("TEMP_OUT_OF_RANGE", f"temp_c={temp}")

    humidity, err = number(raw["humidity_pct"], "humidity_pct")
    if err:
        return False, None, err
    if not 0.0 <= humidity <= 100.0:
        return False, None, error("HUMIDITY_OUT_OF_RANGE", f"humidity_pct={humidity}")

    status = str(raw["status"]).strip()
    if status not in ("OK", "WARN", "ERR"):
        return False, None, error("INVALID_STATUS", f"status={status}")

    return True, {
        "source_type": raw["source_type"],
        "record_id": str(raw["record_id"]).strip(),
        "device_id": device,
        "timestamp_utc": timestamp,
        "temp_c": temp,
        "humidity_pct": humidity,
        "status": status,
    }, None


def fingerprint(record):
    key = "|".join([
        record["device_id"],
        record["timestamp_utc"],
        f"{record['temp_c']:.6f}",
        f"{record['humidity_pct']:.6f}",
    ])
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def quarantine(name, line_number, err, raw_payload):
    return {
        "quarantine_ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source_file": name,
        "line_number": line_number,
        "error_code": err["error_code"],
        "error_detail": err["error_detail"],
        "raw_payload": raw_payload,
    }


def csv_rows(path):
    # errors="strict" demande par le sujet
    text = path.read_text(encoding="utf-8", errors="strict")
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return
    delimiter = ";" if lines[0].count(";") > lines[0].count(",") else ","
    rows = list(csv.reader(lines, delimiter=delimiter))
    header = None
    start = 0
    if any(cell.strip().lower() in HEADERS for cell in rows[0]):
        header = [cell.strip().lower() for cell in rows[0]]
        start = 1

    for index in range(start, len(rows)):
        row = rows[index]
        line_number = index + 1
        payload = delimiter.join(row)
        if len(row) < 5:
            yield None, line_number, error("BAD_COLUMN_COUNT", f"expected 5 columns, got {len(row)}"), payload
            continue
        if header:
            data = dict(zip(header, row))
            device = data.get("sensor_id", data.get("device_id", ""))
            timestamp = data.get("timestamp", data.get("timestamp_utc", ""))
            temp = data.get("temp_c", data.get("temp", ""))
            humidity = data.get("humidity", data.get("humidity_pct", ""))
            status = data.get("status", "")
        else:
            device, timestamp, temp, humidity, status = row[:5]
        yield {
            "source_type": "SENSOR_CSV",
            "record_id": f"CSV-{line_number}",
            "device_id": clean(device),
            "timestamp_utc": clean(timestamp),
            "temp_c": clean(temp),
            "humidity_pct": clean(humidity),
            "status": clean(status),
        }, line_number, None, payload


def api_rows(path):
    data = json.loads(path.read_text(encoding="utf-8", errors="strict"))
    if not isinstance(data, list):
        yield None, 0, error("BAD_JSON_STRUCTURE", "api json is not a list"), ""
        return
    for index, event in enumerate(data, 1):
        payload = json.dumps(event, ensure_ascii=False)
        if not isinstance(event, dict):
            yield None, index, error("BAD_JSON_STRUCTURE", "event is not an object"), payload
            continue
        readings = event.get("readings")
        if not isinstance(readings, list):
            yield None, index, error("BAD_READINGS", "readings is not a list"), payload
            continue
        values = {}
        for reading in readings:
            if isinstance(reading, dict):
                metric = clean(reading.get("metric"))
                if metric in ("temp", "humidity"):
                    values[metric] = clean(reading.get("val"))
        if "temp" not in values or "humidity" not in values:
            yield None, index, error("MISSING_METRIC", "need temp and humidity"), payload
            continue
        yield {
            "source_type": "ESP32_API",
            "record_id": str(event.get("event_id", f"API-{index}")),
            "device_id": clean(event.get("device_id")),
            "timestamp_utc": clean(event.get("timestamp")),
            "temp_c": values["temp"],
            "humidity_pct": values["humidity"],
            "status": "ERR" if event.get("last_error") else "OK",
        }, index, None, payload


def main():
    parser = argparse.ArgumentParser(description="Quality gate for the telemetry lab")
    parser.add_argument("files", nargs="*", help="files to check")
    args = parser.parse_args()
    files = [Path(p) for p in args.files] or DEFAULT_FILES

    CLEAN_PATH.parent.mkdir(parents=True, exist_ok=True)
    QUARANTINE_PATH.parent.mkdir(parents=True, exist_ok=True)

    seen = set()
    total = {"read": 0, "clean": 0, "rejected": 0, "duplicates": 0}
    open_circuit = []

    with open(CLEAN_PATH, "w", encoding="utf-8") as clean_file, \
            open(QUARANTINE_PATH, "w", encoding="utf-8") as quarantine_file:
        for path in files:
            if not path.exists():
                print(f"ERROR: {path} introuvable")
                return 1
            stats = {"read": 0, "clean": 0, "rejected": 0, "duplicates": 0}
            try:
                records = api_rows(path) if path.suffix.lower() == ".json" else csv_rows(path)
                for raw, line_number, err, payload in records:
                    stats["read"] += 1
                    if err is None:
                        ok, record, err = validate_record(raw)
                        if ok:
                            digest = fingerprint(record)
                            if digest in seen:
                                stats["duplicates"] += 1
                                continue
                            seen.add(digest)
                            record["record_hash"] = digest
                            clean_file.write(json.dumps(record, ensure_ascii=False) + "\n")
                            stats["clean"] += 1
                    if err is not None:
                        stats["rejected"] += 1
                        line = quarantine(path.name, line_number, err, payload)
                        quarantine_file.write(json.dumps(line, ensure_ascii=False) + "\n")
            except UnicodeDecodeError as exc:
                stats["read"] += 1
                stats["rejected"] += 1
                print(f"{path.name}: INVALID_UTF8 at byte {exc.start}")

            rate = 100 * stats["rejected"] / stats["read"] if stats["read"] else 0.0
            print(
                f"{path.name}: read={stats['read']} clean={stats['clean']} "
                f"rejected={stats['rejected']} duplicates={stats['duplicates']} "
                f"rejection={rate:.1f}%"
            )
            if rate > 25.0:
                open_circuit.append(path.name)
            for key in total:
                total[key] += stats[key]

    print(
        f"TOTAL: read={total['read']} clean={total['clean']} "
        f"rejected={total['rejected']} duplicates={total['duplicates']}"
    )
    if open_circuit:
        print(f"DATA_QUALITY_CIRCUIT_OPEN: {', '.join(open_circuit)}")
        return 5
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
