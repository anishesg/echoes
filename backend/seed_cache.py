"""Run once locally to pre-generate example query results.
Bundled JSON ships with the image so these queries return instantly on a cold start.

Usage:
    COHERE_API_KEY=... python3 backend/seed_cache.py
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lambda_function as lf  # noqa: E402

SEED_QUERIES = [
    "what if AI replaces programmers?",
    "how will cities change by 2050?",
    "what happens to college?",
    "will humans live on mars?",
]

OUT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cache_seed.json")


def run():
    if not os.environ.get("COHERE_API_KEY"):
        print("ERROR: COHERE_API_KEY not set", file=sys.stderr)
        sys.exit(1)

    out = {}
    for q in SEED_QUERIES:
        print(f"→ seeding: {q!r} (n=24)  ...", flush=True)
        t0 = time.time()
        event = {
            "requestContext": {"http": {"method": "POST"}},
            "body": json.dumps({"question": q, "n": 24}),
        }
        res = lf.handler(event, None)
        dt = time.time() - t0
        if res["statusCode"] != 200:
            print(f"   FAILED in {dt:.1f}s: {res['body'][:200]}", flush=True)
            continue
        body = json.loads(res["body"])
        key = lf._cache_key(q, None, 24)
        out[key] = {"question": q, "n": 24, "payload": body}
        print(f"   ok · {len(body.get('scenarios',[]))} scenarios · {dt:.1f}s", flush=True)

    with open(OUT_PATH, "w") as f:
        json.dump(out, f)
    print(f"\n→ wrote {len(out)} entries to {OUT_PATH}")


if __name__ == "__main__":
    run()
