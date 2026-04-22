import hashlib
import json
import math
import os
import base64
import threading
import time
import urllib.request
import urllib.error
from concurrent.futures import ThreadPoolExecutor, as_completed

COHERE_API_KEY = os.environ.get("COHERE_API_KEY", "")
COHERE_BASE = "https://api.cohere.com/v2"

CHAT_MODEL = os.environ.get("COHERE_CHAT_MODEL", "command-a-03-2025")
EMBED_MODEL = os.environ.get("COHERE_EMBED_MODEL", "embed-v4.0")
RERANK_MODEL = os.environ.get("COHERE_RERANK_MODEL", "rerank-v3.5")

# ------- simple in-memory LRU-ish cache -------
_CACHE = {}
_CACHE_ORDER = []
_CACHE_MAX = 64
_CACHE_LOCK = threading.Lock()
_SEED_KEYS = set()  # keys loaded from bundled seed; get artificial delay on hit
_SEED_LOADED = False

# artificial delay on seed-cache hits so loading animation still plays
SEED_HIT_DELAY_S = float(os.environ.get("SEED_HIT_DELAY_S", "6"))


def _load_seed_once():
    """Load `cache_seed.json` (if present) into _CACHE. Called lazily on first handler invocation."""
    global _SEED_LOADED
    if _SEED_LOADED:
        return
    _SEED_LOADED = True
    seed_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cache_seed.json")
    if not os.path.isfile(seed_path):
        return
    try:
        with open(seed_path) as f:
            data = json.load(f)
        with _CACHE_LOCK:
            for key, entry in data.items():
                _CACHE[key] = entry["payload"]
                _CACHE_ORDER.append(key)
                _SEED_KEYS.add(key)
        print(f"[seed] loaded {len(data)} pre-cached queries", flush=True)
    except Exception as e:
        print(f"[seed] failed to load {seed_path}: {e}", flush=True)


def _cache_key(question, parent, n):
    h = hashlib.sha256()
    h.update(question.strip().lower().encode())
    h.update(b"|")
    if parent:
        h.update((parent.get("title", "") + "||" + parent.get("description", "")).encode())
    h.update(b"|")
    h.update(str(n).encode())
    return h.hexdigest()


def _cache_get(key):
    with _CACHE_LOCK:
        v = _CACHE.get(key)
        if v is not None:
            try:
                _CACHE_ORDER.remove(key); _CACHE_ORDER.append(key)
            except ValueError:
                pass
        return v


def _cache_put(key, value):
    with _CACHE_LOCK:
        _CACHE[key] = value
        _CACHE_ORDER.append(key)
        while len(_CACHE_ORDER) > _CACHE_MAX:
            old = _CACHE_ORDER.pop(0)
            _CACHE.pop(old, None)


def cohere_post(path, payload, timeout=240):
    req = urllib.request.Request(
        f"{COHERE_BASE}{path}",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {COHERE_API_KEY}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Cohere {path} HTTP {e.code}: {body[:500]}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"Cohere {path} URL error: {e}")


SCENARIO_SCHEMA = {
    "type": "object",
    "properties": {
        "scenarios": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "description": {"type": "string"},
                    "optimism": {"type": "number"},
                    "likelihood": {"type": "number"},
                    "horizon_years": {"type": "number"},
                    "key_actors": {"type": "array", "items": {"type": "string"}},
                    "tag": {"type": "string"},
                },
                "required": [
                    "title",
                    "description",
                    "optimism",
                    "likelihood",
                    "horizon_years",
                    "tag",
                ],
            },
        }
    },
    "required": ["scenarios"],
}

SYSTEM_PROMPT = """You are a futurist imagination engine. Given a question or premise, you output a JSON object with a `scenarios` array of diverse, vivid, specific futures.

Cover the full space of possibility: utopian, dystopian, mundane, absurd, counterintuitive, technological, political, cultural, personal, economic, geopolitical. Avoid clichés. Use surprising angles.

Each scenario must include:
- title: 3-8 word punchy headline
- description: 2-3 concrete sentences describing exactly what happens and why
- optimism: 1 (catastrophic for humanity) to 10 (wonderful for humanity)
- likelihood: 1 (extremely unlikely) to 10 (near-certain)
- horizon_years: years from now until this plays out
- key_actors: 1-4 entities (people, orgs, nations, technologies) driving it
- tag: one of: utopian, dystopian, mundane, black_swan, technological, societal, personal, economic, geopolitical, absurd, cultural

Include AT LEAST:
- 3 "black swan" scenarios (likelihood 1-3) that would rewrite history
- 3 mundane/muddle-through scenarios (optimism 4-6, likelihood 6-9)
- 2 counterintuitive scenarios where common assumptions flip
- 2 deeply personal/human-scale scenarios
Make them specific, not abstract. Vary tags.
"""


def _text_from_chat(res):
    msg = res.get("message", {})
    content = msg.get("content") or []
    parts = []
    for c in content:
        if isinstance(c, dict) and c.get("type") == "text":
            parts.append(c.get("text", ""))
    return "".join(parts).strip()


def _generate_batch(question, n, parent, lens):
    """Generate a single batch of scenarios biased toward a 'lens' (e.g. utopian, dystopian, black_swan, mundane).
    Running multiple batches in parallel halves wall-clock time AND increases diversity."""
    if parent:
        user_prompt = (
            f"Original question: {question}\n\n"
            f"Branching from THIS scenario (treat as the new present):\n"
            f"  {parent.get('title','')}: {parent.get('description','')}\n\n"
            f"Generate {n} follow-on scenarios {lens}. Return JSON only."
        )
    else:
        user_prompt = (
            f"Question: {question}\n\n"
            f"Generate exactly {n} future scenarios {lens}. "
            f"Each must be specific, vivid, and non-clichéd. Return JSON only."
        )
    payload = {
        "model": CHAT_MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        "response_format": {"type": "json_object", "schema": SCENARIO_SCHEMA},
        "temperature": 0.95,
        "max_tokens": 3500,
    }
    res = cohere_post("/chat", payload, timeout=240)
    text = _text_from_chat(res)
    if not text:
        raise RuntimeError(f"empty chat response: {json.dumps(res)[:400]}")
    data = json.loads(text)
    out = data.get("scenarios", []) or []
    for s in out:
        s.setdefault("key_actors", [])
        s["optimism"] = float(s.get("optimism", 5))
        s["likelihood"] = float(s.get("likelihood", 5))
        s["horizon_years"] = float(s.get("horizon_years", 5))
    return out[:n]


_LENSES = [
    "leaning REALISTIC / MUNDANE: concrete near-term trajectories, muddle-through outcomes, incremental tech adoption, policy drift (optimism 3-8, likelihood 5-9)",
    "leaning BOLD / TRANSFORMATIVE: utopian breakthroughs, radical social reorganization, surprising positive leaps, and sharp dystopian collapses (mix optimism 1-10, likelihood 3-7)",
    "leaning WILDCARD / PERSONAL: black-swans that rewrite history, absurd-but-plausible twists, counterintuitive flips where common assumptions invert, and deeply personal human-scale scenarios (mix all, likelihood 1-5 for most)",
]


def generate_scenarios(question, n=24, parent=None):
    """Generate `n` scenarios by splitting into parallel batches with diverging lenses.
    Parallelism cuts wall-clock time roughly in proportion to the number of batches."""
    if parent or n <= 8:
        lens = "that plausibly follow from that parent path — mix boring continuations, sharp turns, and one wildcard" if parent else "mixing utopian, dystopian, mundane, black-swan, and counterintuitive angles"
        return _generate_batch(question, n, parent, lens)

    # Split n into 3 balanced batches
    base = n // 3
    remainder = n - base * 3
    sizes = [base + (1 if i < remainder else 0) for i in range(3)]

    scenarios = []
    errors = []
    with ThreadPoolExecutor(max_workers=3) as pool:
        futs = [pool.submit(_generate_batch, question, sz, parent, lens) for sz, lens in zip(sizes, _LENSES)]
        for fut in as_completed(futs):
            try:
                scenarios.extend(fut.result())
            except Exception as e:
                errors.append(str(e))
    if not scenarios and errors:
        raise RuntimeError("all batches failed: " + " | ".join(errors))
    return scenarios[:n]


def embed_texts(texts):
    payload = {
        "model": EMBED_MODEL,
        "texts": texts,
        "input_type": "clustering",
        "embedding_types": ["float"],
        "output_dimension": 256,
    }
    res = cohere_post("/embed", payload)
    emb = res.get("embeddings", {})
    if isinstance(emb, dict):
        return emb.get("float") or emb.get("float_") or []
    return emb


def rerank_docs(query, docs):
    payload = {
        "model": RERANK_MODEL,
        "query": query,
        "documents": docs,
        "top_n": len(docs),
    }
    res = cohere_post("/rerank", payload)
    scores = [0.0] * len(docs)
    for r in res.get("results", []):
        idx = r.get("index")
        if idx is not None and 0 <= idx < len(docs):
            scores[idx] = float(r.get("relevance_score", 0.0))
    return scores


def cosine(a, b):
    dot = 0.0
    na = 0.0
    nb = 0.0
    for x, y in zip(a, b):
        dot += x * y
        na += x * x
        nb += y * y
    if na == 0 or nb == 0:
        return 0.0
    return dot / (math.sqrt(na) * math.sqrt(nb))


def build_edges(embeddings, k=3):
    n = len(embeddings)
    edges = []
    seen = set()
    for i in range(n):
        sims = [(j, cosine(embeddings[i], embeddings[j])) for j in range(n) if j != i]
        sims.sort(key=lambda x: -x[1])
        for j, s in sims[:k]:
            a, b = (i, j) if i < j else (j, i)
            key = (a, b)
            if key in seen:
                continue
            seen.add(key)
            edges.append({"source": a, "target": b, "weight": float(s)})
    return edges


def cors_headers():
    return {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Headers": "Content-Type,Authorization",
        "Access-Control-Allow-Methods": "POST,OPTIONS,GET",
        "Content-Type": "application/json",
    }


def _resp(status, payload):
    return {
        "statusCode": status,
        "headers": cors_headers(),
        "body": json.dumps(payload),
    }


def handler(event, context):
    method = (
        event.get("requestContext", {}).get("http", {}).get("method")
        or event.get("httpMethod")
        or "POST"
    ).upper()

    if method == "OPTIONS":
        return {"statusCode": 204, "headers": cors_headers(), "body": ""}

    if method == "GET":
        _load_seed_once()
        seeded = []
        for k in _SEED_KEYS:
            entry = _CACHE.get(k)
            if entry and entry.get("question"):
                seeded.append(entry["question"])
        return _resp(200, {
            "ok": True,
            "service": "echoes",
            "models": {"chat": CHAT_MODEL, "embed": EMBED_MODEL, "rerank": RERANK_MODEL},
            "seeded_queries": sorted(seeded),
        })

    try:
        body_str = event.get("body") or "{}"
        if event.get("isBase64Encoded"):
            body_str = base64.b64decode(body_str).decode("utf-8")
        body = json.loads(body_str) if isinstance(body_str, str) else body_str
    except Exception:
        body = {}

    question = (body.get("question") or "").strip()
    parent = body.get("parent")
    try:
        n = int(body.get("n") or (6 if parent else 24))
    except Exception:
        n = 6 if parent else 24
    n = max(3, min(40, n))

    if not question:
        return _resp(400, {"error": "question required"})
    if not COHERE_API_KEY:
        return _resp(500, {"error": "COHERE_API_KEY not configured"})

    _load_seed_once()
    ckey = _cache_key(question, parent, n)
    cached = _cache_get(ckey)
    if cached is not None:
        # Seed hits: artificially delay so the loading animation gets to play out.
        # This keeps the experience consistent — users don't get whiplash between
        # instant (cached) and slow (live) queries.
        if ckey in _SEED_KEYS and SEED_HIT_DELAY_S > 0:
            time.sleep(SEED_HIT_DELAY_S)
        return _resp(200, cached)

    try:
        t0 = time.time()
        scenarios = generate_scenarios(question, n=n, parent=parent)
        if not scenarios:
            return _resp(502, {"error": "no scenarios generated"})
        t_chat = time.time() - t0

        texts = [f"{s['title']}. {s['description']}" for s in scenarios]

        # embed + rerank in parallel — they're independent
        t1 = time.time()
        embeddings = None; relevance = None; err = []
        with ThreadPoolExecutor(max_workers=2) as pool:
            f_e = pool.submit(embed_texts, texts)
            f_r = pool.submit(rerank_docs, question, texts)
            try: embeddings = f_e.result()
            except Exception as e: err.append(f"embed: {e}")
            try: relevance = f_r.result()
            except Exception as e: err.append(f"rerank: {e}")
        if err:
            raise RuntimeError("; ".join(err))
        t_er = time.time() - t1

        for s, r in zip(scenarios, relevance):
            s["relevance"] = r

        edges = build_edges(embeddings, k=3)

        result = {
            "question": question,
            "parent": parent,
            "scenarios": scenarios,
            "embeddings": embeddings,
            "edges": edges,
            "timing": {"chat_s": round(t_chat, 1), "embed_rerank_s": round(t_er, 1)},
        }
        _cache_put(ckey, result)
        return _resp(200, result)
    except Exception as e:
        return _resp(500, {"error": str(e)})
