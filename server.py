"""Echoes · production web server.

Single-service deploy: serves the static frontend and the /api endpoint.
Runs anywhere: Railway, Render, Fly, local — just set COHERE_API_KEY and PORT.
"""
from __future__ import annotations

import json
import mimetypes
import os
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.abspath(__file__))
FRONTEND = os.path.join(ROOT, "frontend")
BACKEND = os.path.join(ROOT, "backend")
sys.path.insert(0, BACKEND)

import lambda_function as lf  # noqa: E402


PORT = int(os.environ.get("PORT", "8000"))
HOST = os.environ.get("HOST", "0.0.0.0")

mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("image/svg+xml", ".svg")


class Handler(BaseHTTPRequestHandler):
    server_version = "echoes/0.1"

    # --- helpers ---
    def _set(self, status=200, ctype="text/plain", cache="public, max-age=60"):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", cache)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "POST,GET,OPTIONS")
        self.end_headers()

    def do_OPTIONS(self):
        self._set(204, cache="no-store")

    # --- routing ---
    def do_GET(self):
        path = self.path.split("?", 1)[0]

        if path == "/healthz":
            self._set(200, "application/json", cache="no-store")
            self.wfile.write(b'{"ok":true}')
            return

        if path == "/api":
            res = lf.handler({"requestContext": {"http": {"method": "GET"}}}, None)
            self._set(res["statusCode"], "application/json", cache="no-store")
            self.wfile.write(res["body"].encode("utf-8"))
            return

        # static: map / -> index.html; resolve safely within FRONTEND
        rel = path.lstrip("/") or "index.html"
        full = os.path.abspath(os.path.join(FRONTEND, rel))
        if not full.startswith(FRONTEND) or not os.path.isfile(full):
            # SPA fallback — not strictly needed but safe
            full = os.path.join(FRONTEND, "index.html")
            if not os.path.isfile(full):
                self._set(404, "text/plain", cache="no-store"); self.wfile.write(b"not found"); return

        ctype, _ = mimetypes.guess_type(full)
        ctype = ctype or "application/octet-stream"
        with open(full, "rb") as f:
            data = f.read()
        # config.js must never be cached (may be rewritten per env)
        cache = "no-store" if full.endswith("config.js") else "public, max-age=300"
        self._set(200, ctype, cache=cache)
        self.wfile.write(data)

    def do_POST(self):
        if self.path.split("?", 1)[0] != "/api":
            self._set(404, cache="no-store"); self.wfile.write(b"not found"); return
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length).decode("utf-8") if length else "{}"
        event = {"requestContext": {"http": {"method": "POST"}}, "body": body}
        try:
            res = lf.handler(event, None)
        except Exception as e:
            traceback.print_exc()
            res = {"statusCode": 500, "body": json.dumps({"error": str(e)})}
        self._set(res["statusCode"], "application/json", cache="no-store")
        self.wfile.write(res["body"].encode("utf-8"))

    def log_message(self, fmt, *args):
        sys.stderr.write("%s [%s] %s\n" % (
            self.log_date_time_string(),
            self.address_string(),
            fmt % args,
        ))


class ThreadedServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def rewrite_config_js():
    """On boot, ensure frontend/config.js points /api to same origin."""
    path = os.path.join(FRONTEND, "config.js")
    content = 'window.ECHOES_API = "/api";\n'
    try:
        with open(path, "w") as f:
            f.write(content)
    except Exception:
        pass


def main():
    if not os.environ.get("COHERE_API_KEY"):
        print("FATAL: COHERE_API_KEY not set", file=sys.stderr)
        sys.exit(1)
    rewrite_config_js()
    # eager-load the bundled seed cache (safe no-op if the file isn't present)
    try:
        lf._load_seed_once()
    except Exception as e:
        print(f"[seed] skipped: {e}", file=sys.stderr)
    print(f"→ echoes listening on http://{HOST}:{PORT}")
    ThreadedServer((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
