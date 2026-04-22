# ECHOES

> An instrument for mapping possible futures.

Ask a question about what might happen — technological, political, personal, planetary. Echoes uses **Cohere** to generate thirty divergent futures, projects them into a semantic plane, and lets you walk through the map and branch into any timeline.

<p align="center">
  <img src="https://img.shields.io/badge/python-3.12-ffd43b" />
  <img src="https://img.shields.io/badge/cohere-command_r+ · embed_v4 · rerank-ff6a1f" />
  <img src="https://img.shields.io/badge/deploy-railway-0b0d12" />
  <img src="https://img.shields.io/badge/frontend-vanilla_d3-e8e7e0" />
</p>

---

## How it works

Echoes is a thin, fast web app that orchestrates **three** Cohere capabilities into a single interactive tool.

| step | model | what it does |
|------|-------|--------------|
| **01 · GENERATE** | `command-a-03-2025` | Produces 30 distinct, vivid future scenarios, each tagged with optimism, likelihood, time-horizon, and key actors. JSON-mode with a schema. |
| **02 · EMBED** | `embed-v4.0` | Converts each scenario to a 256-dim vector. Pairwise cosine similarity seeds a force-directed layout, so semantically similar futures cluster on screen. |
| **03 · RERANK** | `rerank-v3.5` | Scores each scenario's relevance to your original question. On-point futures glow; peripheral ones fade. |

Click any node → the app asks Command R+ to generate six **descendant** scenarios branching from that one, adds them to the map, and draws dashed amber lines to the parent.

## Design

- **Aesthetic**: scientific instrument. Warm-neutral dark surface, Instrument Serif display, IBM Plex Sans / Mono. One signal color: amber.
- **Graph**: precise outlined nodes over a faint coordinate grid. Color = optimism, radius = likelihood, glow = relevance. Labels appear only on high-relevance / branched nodes to keep the plane quiet.
- **Inspector**: right-rail readout with typographic metrics, tabular numbers, and a single decisive action.

## Stack

- **Frontend**: vanilla HTML/CSS + D3 v7, no build step.
- **Backend**: single Python stdlib server (`server.py`) that serves the static frontend and a `/api` endpoint. The endpoint is literally a Lambda-shaped handler (`backend/lambda_function.py`) invoked in-process, so the same code can be deployed serverlessly or as a container.
- **Dependencies**: zero. Stdlib only.

## Run locally

```bash
export COHERE_API_KEY=sk-...
python3 server.py
open http://localhost:8000
```

## Deploy to Railway

The repo includes a `Dockerfile` and `railway.json`. With the Railway CLI:

```bash
railway login
railway init
railway up                 # builds Dockerfile, provisions container
railway variables --set COHERE_API_KEY=sk-...
railway domain             # mints a public https://*.up.railway.app URL
```

Or connect the GitHub repo in the Railway dashboard and add `COHERE_API_KEY` as an env var.

## Repo layout

```
echoes/
├── server.py                   # prod server (stdlib http.server + API dispatcher)
├── Dockerfile                  # container image for Railway / anywhere
├── railway.json                # Railway build + healthcheck config
├── requirements.txt            # empty (stdlib only); kept for nixpacks
├── backend/
│   └── lambda_function.py      # the /api brain: Cohere calls + graph build
└── frontend/
    ├── index.html              # single-page app
    ├── style.css               # the whole design system
    ├── app.js                  # D3 force layout + interaction
    └── config.js               # rewritten on boot (points /api → same origin)
```

## Why

Most "future" tools are prediction engines that collapse possibility into a single answer. Echoes does the opposite: it spreads possibility out, makes it spatial, and treats divergence as the product. It's built for imagination, not forecasting.

---

<sup>Built with Cohere. Typeset in Instrument Serif / IBM Plex.</sup>
