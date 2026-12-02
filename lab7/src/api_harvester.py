#!/usr/bin/env python3
import argparse
import json
import random
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
DEFAULT_URL = "http://127.0.0.1:8088/v1/events"
DEFAULT_OUT = BASE / "data/raw/harvested_api.json"
DEFAULT_LOG = BASE / "logs/harvester.log"


def log(message, log_path):
    # j'ecris tout dans le meme fichier pour pouvoir relire apres
    line = f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {message}"
    print(line)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def get_page(base_url, page, limit, token, log_path, max_retries=4):
    # retourne (events, exit_code). exit_code = None si c'est bon
    strict = False
    retries = 0
    rate_hits = 0
    params = {"page": page, "limit": limit}

    while True:
        if strict:
            params["strict"] = "1"
        url = f"{base_url}?{urllib.parse.urlencode(params)}"
        request = urllib.request.Request(
            url,
            headers={
                "Accept": "application/json",
                "Authorization": f"Bearer {token}",
                "User-Agent": "B1-AI-Pipeline/1.0",
            },
        )

        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                status = response.status
                headers = dict(response.headers)
                body = response.read()
        except urllib.error.HTTPError as e:
            status = e.code
            headers = dict(e.headers)
            body = e.read()
        except urllib.error.URLError as e:
            log(f"URL ERROR page={page} {e}", log_path)
            return None, 4

        # 401 = mauvais token, on insiste pas
        if status == 401:
            log(f"AUTH FAILED page={page} status=401 headers={headers}", log_path)
            return None, 3

        # 429 = il faut attendre le Retry-After
        if status == 429:
            rate_hits += 1
            wait = headers.get("Retry-After", "2")
            try:
                wait = int(wait)
            except ValueError:
                wait = 2
            log(f"RATE LIMIT page={page} status=429 Retry-After={wait}s", log_path)
            time.sleep(wait)
            if rate_hits > 20:
                log(f"TOO MANY 429 page={page}", log_path)
                return None, 4
            continue

        # 503 = backoff exponentiel + jitter
        if status == 503:
            retries += 1
            if retries > max_retries:
                log(f"MAX RETRIES page={page} status=503", log_path)
                return None, 4
            delay = min(2 ** retries, 16) * random.uniform(0.5, 1.5)
            log(f"BACKOFF page={page} status=503 attempt={retries} sleep={delay:.2f}s", log_path)
            time.sleep(delay)
            continue

        if status != 200:
            log(f"HTTP ERROR page={page} status={status} headers={headers}", log_path)
            return None, 4

        # le body de la page 4 est coupe si strict != 1
        try:
            payload = json.loads(body.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            offset = getattr(e, "pos", 0)
            log(
                f"BAD JSON page={page} status={status} headers={headers} "
                f"byte_offset={offset}",
                log_path,
            )
            if not strict:
                strict = True
                log(f"RETRY page={page} with strict=1", log_path)
                continue
            return None, 4

        events = payload.get("events")
        if not isinstance(events, list):
            log(f"BAD PAYLOAD page={page} no events list", log_path)
            return None, 4
        return events, None


def main():
    parser = argparse.ArgumentParser(description="Harvest the chaos API")
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument("--token", default="b1-token")
    parser.add_argument("--limit", type=int, default=25)
    parser.add_argument("--output", default=str(DEFAULT_OUT))
    parser.add_argument("--log", default=str(DEFAULT_LOG))
    parser.add_argument("--max-retries", type=int, default=4)
    args = parser.parse_args()

    log_path = Path(args.log)
    log("START harvester", log_path)

    all_events = []
    page = 1
    while True:
        events, code = get_page(
            args.url, page, args.limit, args.token, log_path, args.max_retries
        )
        if code is not None:
            log(f"STOP harvester exit={code}", log_path)
            return code
        if len(events) == 0:
            log(f"END page={page} events=0", log_path)
            break
        all_events.extend(events)
        log(f"OK page={page} events={len(events)} total={len(all_events)}", log_path)
        page += 1

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with open(output, "w", encoding="utf-8") as f:
        json.dump(all_events, f, indent=2, ensure_ascii=False)

    log(f"DONE events={len(all_events)} file={output}", log_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
