"""Cache-Preserving Local HTTP Proxy for Claude Code (CLI, Desktop, VS Code).

Usage:
    # Terminal 1:
    python3 -m claude_lp_router proxy --port 8787
    # Terminal 2:
    ANTHROPIC_BASE_URL=http://127.0.0.1:8787 claude

How it routes AUTOMATICALLY without breaking prompt prefix caches:
- Inspects every POST /v1/messages request locally before forwarding to https://api.anthropic.com.
- If `len(messages) > 2` (active mid-thread conversation holding a hot prompt prefix cache),
  the proxy LOCKS the original model untouched (zero cache bust!).
- If `len(messages) <= 2` (fresh isolated subagent or new task boundary), the proxy classifies
  checkability and rewrites `model` to the LP-optimal tier (`claude-haiku-...` / `sonnet` / `opus`).
"""
from __future__ import annotations
import http.server
import json
import urllib.request
import urllib.error
from typing import Any
from .hook import append_ledger, classify_subagent_task

UPSTREAM_DEFAULT = "https://api.anthropic.com"

TIER_TO_MODEL = {
    "haiku":  "claude-haiku-4-5-20251001",
    "sonnet": "claude-sonnet-4-6",
    "opus":   "claude-opus-4-6",
}


def route_api_request_body(body: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Pure routing function (easily unit-tested): lock mid-session cache, route fresh boundaries."""
    msgs = body.get("messages") or []
    orig_model = str(body.get("model") or "")
    # Prefix-cache protection rule: NEVER switch model once a thread has >2 messages!
    if len(msgs) > 2:
        return body, {
            "action": "cache_lock",
            "original_model": orig_model,
            "routed_model": orig_model,
            "reason": f"Active thread ({len(msgs)} messages) -> locked model to preserve prompt prefix cache.",
        }

    # Extract first user prompt text for boundary checkability classification
    first_text = ""
    for m in msgs:
        if isinstance(m, dict) and m.get("role") == "user":
            c = m.get("content", "")
            first_text = c if isinstance(c, str) else " ".join(
                str(b.get("text", "")) for b in c if isinstance(b, dict)
            )
            break

    decision = classify_subagent_task(first_text)
    target_tier = decision["recommended_model"]
    target_model = TIER_TO_MODEL.get(target_tier, orig_model)
    rewritten = dict(body)
    if target_tier != "opus" and target_model:
        rewritten["model"] = target_model
    return rewritten, {
        "action": "boundary_route",
        "original_model": orig_model,
        "routed_model": rewritten.get("model", orig_model),
        **decision,
    }


def serve_proxy(host: str = "127.0.0.1", port: int = 8787, upstream: str = UPSTREAM_DEFAULT) -> None:
    class LPProxyHandler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b""
            out_body = raw
            if self.path.startswith("/v1/messages") and raw:
                try:
                    parsed = json.loads(raw.decode("utf-8"))
                    routed_body, meta = route_api_request_body(parsed)
                    out_body = json.dumps(routed_body).encode("utf-8")
                    if meta.get("action") == "boundary_route":
                        append_ledger({"event": "proxy_route", **meta})
                except Exception:
                    out_body = raw

            url = upstream.rstrip("/") + self.path
            fwd_headers = {
                k: v for k, v in self.headers.items()
                if k.lower() not in ("host", "content-length", "connection")
            }
            fwd_headers["Content-Length"] = str(len(out_body))
            req = urllib.request.Request(url, data=out_body, headers=fwd_headers, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=180) as resp:
                    resp_bytes = resp.read()
                    self.send_response(resp.status)
                    for hk, hv in resp.getheaders():
                        if hk.lower() not in ("transfer-encoding", "connection", "content-length"):
                            self.send_header(hk, hv)
                    self.send_header("Content-Length", str(len(resp_bytes)))
                    self.end_headers()
                    self.wfile.write(resp_bytes)
            except urllib.error.HTTPError as e:
                err_b = e.read()
                self.send_response(e.code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(err_b)))
                self.end_headers()
                self.wfile.write(err_b)

        def log_message(self, fmt, *args):
            print(f"[claude-lp-proxy] {fmt % args}", flush=True)

    print(f"[claude-lp-proxy] Listening on http://{host}:{port} -> {upstream}", flush=True)
    print(f"[claude-lp-proxy] Run: ANTHROPIC_BASE_URL=http://{host}:{port} claude", flush=True)
    http.server.ThreadingHTTPServer((host, port), LPProxyHandler).serve_forever()
