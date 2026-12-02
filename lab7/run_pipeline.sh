#!/usr/bin/env bash
# NOTE /
# I used AI to help me improve the readability of my notes and my code.
# I also used AI to improve my code and to accelerate my work.

set -u

cd "$(dirname "$0")"

echo "[1/4] Phase 1: check daemon and forensics"
# phase 1 was already run, I just check the artifacts here
if [ ! -x bin/sensor_daemon ]; then
    gcc -Wall -Wextra -O2 src/sensor_daemon.c -o bin/sensor_daemon || exit 1
fi
if [ ! -f logs/forensics_report.txt ]; then
    echo "missing logs/forensics_report.txt"
    exit 1
fi

echo "[2/4] Phase 2: HTTP harvester"
python3 src/mock_chaos_api.py --port 8088 > logs/chaos_api_test.log 2>&1 &
server_pid=$!
sleep 1
python3 src/api_harvester.py
code=$?
kill "$server_pid" 2>/dev/null
wait "$server_pid" 2>/dev/null
if [ "$code" -ne 0 ]; then
    echo "phase 2 failed with exit $code"
    exit "$code"
fi

echo "[3/4] Phase 3: quality gate"
python3 src/quality_gate.py
code=$?
if [ "$code" -ne 0 ]; then
    echo "phase 3 failed with exit $code"
    exit "$code"
fi

echo "[4/4] Phase 4: database"
python3 src/db_loader.py
code=$?
if [ "$code" -ne 0 ]; then
    echo "phase 4 failed with exit $code"
    exit "$code"
fi
python3 src/db_loader.py
code=$?
if [ "$code" -ne 0 ]; then
    echo "phase 4 second load failed with exit $code"
    exit "$code"
fi

echo
echo "=== final audit ==="
sqlite3 data/telemetry.db "SELECT 'devices', COUNT(*) FROM devices UNION ALL SELECT 'readings', COUNT(*) FROM telemetry_readings UNION ALL SELECT 'runs', COUNT(*) FROM ingestion_runs;"
echo "pipeline done"
