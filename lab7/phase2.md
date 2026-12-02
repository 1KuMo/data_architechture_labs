PHASE 2

2.1 local chaos api

FIRST TERMINAL : I start the server :

```
[toadmini@toadmini lab7]$ python3 src/mock_chaos_api.py --port 8088
```

The server serve `GET /v1/events?page=1&limit=25` and it need `Authorization: Bearer b1-token`. If the token is missing or wrong it send 401. Every 3rd authenticated request it send 429 with `Retry-After: 2`. Around 20% of the time it send 503. And the page 4 is corrupt (body cut) unless we pass `strict=1`.

2.2 harvester

I wrote `src/api_harvester.py` with only `urllib` from the stdlib, like the subject ask. It loop on the pages until the API return an empty list. It always send the bearer token. For 401 I exit 3 because retry will not help. For 429 I sleep exactly the `Retry-After` value. For 503 I do exponential backoff with jitter, max 4 retry, and if it still fail I exit 4. If `json.loads` fail I log the status, the headers and the byte offset, then I retry the same page with `strict=1`. If it fail again I exit 4.

SECOND TERMINAL :

```
[toadmini@toadmini lab7]$ python3 src/api_harvester.py
2026-12-02T09:31:12Z START harvester
2026-12-02T09:31:12Z OK page=1 events=25 total=25
2026-12-02T09:31:12Z BACKOFF page=2 status=503 attempt=1 sleep=2.32s
2026-12-02T09:31:15Z RATE LIMIT page=2 status=429 Retry-After=2s
2026-12-02T09:31:17Z OK page=2 events=25 total=50
2026-12-02T09:31:17Z OK page=3 events=25 total=75
2026-12-02T09:31:17Z RATE LIMIT page=4 status=429 Retry-After=2s
2026-12-02T09:31:19Z BAD JSON page=4 status=200 headers={...} byte_offset=60
2026-12-02T09:31:19Z RETRY page=4 with strict=1
2026-12-02T09:31:19Z OK page=4 events=25 total=100
2026-12-02T09:31:21Z RATE LIMIT page=5 status=429 Retry-After=2s
2026-12-02T09:31:21Z END page=5 events=0
2026-12-02T09:31:21Z DONE events=100 file=.../data/raw/harvested_api.json
[toadmini@toadmini lab7]$ echo $?
0
```

So the harvester got 100 events and write them in `data/raw/harvested_api.json`. The log is in `logs/harvester.log`.
