import json
import os
import math
import base64
import urllib.request
import urllib.error

COHERE_API_KEY = os.environ.get("COHERE_API_KEY", "")
COHERE_BASE = "https://api.cohere.com/v2"

CHAT_MODEL = os.environ.get("COHERE_CHAT_MODEL", "command-a-03-2025")
EMBED_MODEL = os.environ.get("COHERE_EMBED_MODEL", "embed-v4.0")
RERANK_MODEL = os.environ.get("COHERE_RERANK_MODEL", "rerank-v3.5")


def cohere_post(path, payload, timeout=90):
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


def generate_scenarios(question, n=30, parent=None):
    if parent:
        user_prompt = (
            f"Original question: {question}\n\n"
            f"You are branching from THIS SPECIFIC SCENARIO (treat it as the new present reality):\n"
            f"  Title: {parent.get('title','')}\n"
            f"  Description: {parent.get('description','')}\n"
            f"  Horizon: {parent.get('horizon_years','?')} years out\n\n"
            f"Generate {n} follow-on scenarios that could emerge FROM that path playing out. "
            f"Each must take the parent scenario as given, then diverge. Return JSON only."
        )
    else:
        user_prompt = (
            f"Question: {question}\n\n"
            f"Generate exactly {n} diverse future scenarios. Return JSON only matching the schema."
        )
    payload = {
        "model": CHAT_MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        "response_format": {"type": "json_object", "schema": SCENARIO_SCHEMA},
        "temperature": 0.9,
        "max_tokens": 6000,
    }
    res = cohere_post("/chat", payload)
    text = _text_from_chat(res)
    if not text:
        raise RuntimeError(f"empty chat response: {json.dumps(res)[:400]}")
    data = json.loads(text)
    scenarios = data.get("scenarios", [])[:n]
    for s in scenarios:
        s.setdefault("key_actors", [])
        s["optimism"] = float(s.get("optimism", 5))
        s["likelihood"] = float(s.get("likelihood", 5))
        s["horizon_years"] = float(s.get("horizon_years", 5))
    return scenarios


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
        return _resp(200, {"ok": True, "service": "echoes", "models": {
            "chat": CHAT_MODEL, "embed": EMBED_MODEL, "rerank": RERANK_MODEL
        }})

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
        n = int(body.get("n") or (6 if parent else 30))
    except Exception:
        n = 6 if parent else 30
    n = max(3, min(40, n))

    if not question:
        return _resp(400, {"error": "question required"})
    if not COHERE_API_KEY:
        return _resp(500, {"error": "COHERE_API_KEY not configured"})

    try:
        scenarios = generate_scenarios(question, n=n, parent=parent)
        if not scenarios:
            return _resp(502, {"error": "no scenarios generated"})

        texts = [f"{s['title']}. {s['description']}" for s in scenarios]
        embeddings = embed_texts(texts)
        relevance = rerank_docs(question, texts)

        for s, r in zip(scenarios, relevance):
            s["relevance"] = r

        edges = build_edges(embeddings, k=3)

        return _resp(200, {
            "question": question,
            "parent": parent,
            "scenarios": scenarios,
            "embeddings": embeddings,
            "edges": edges,
        })
    except Exception as e:
        return _resp(500, {"error": str(e)})
