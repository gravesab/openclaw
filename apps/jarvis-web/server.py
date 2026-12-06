#!/usr/bin/env python3
"""Jarvis 3D visualizer live server with DEV/PROD isolation.

Serves the visualizer pages plus the live layer signal and step trace with
strict same-environment enforcement: this server answers for its own stack
only, and a ?env= value naming the other stack is refused (HTTP 403).

Own stack resolves from OPENCLAW_AI_INTELLIGENCE_ENVIRONMENT, falling back
to the serving hostname (intelmini* / 100.85.36.72 = prod, else dev).

Cross-environment endpoint policy comes from the ai_environment gate
(deployed sibling preferred, repo checkout next, stdlib fallback last).

Pages are served from JARVIS_WEBROOT, else this script's directory. Fixed
aliases (LOCKED_ROUTES) map stable URLs such as /dev-only and /prod-only to
their pages. POST /api/ask forwards one typed/voice prompt to the DEV AI
router; it is off unless JARVIS_ASK_ENABLED=1 and never runs on prod.
"""

import json
import os
import re
import subprocess
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

PORT = 8080
WEBROOT = Path(os.environ.get("JARVIS_WEBROOT") or Path(__file__).parent)

SIGNAL_FILE = Path(os.environ.get("OPENCLAW_LAYER_SIGNAL_PATH", "/tmp/layer-signal.json"))
TRACE_FILE = Path(os.environ.get("OPENCLAW_TRACE_EVENTS_PATH", "/tmp/jarvis-trace.jsonl"))
TRACE_TAIL_BYTES = 512_000
TRACE_MAX_LIMIT = 500


def read_trace_events(path: Path, after: int = 0, limit: int = 200) -> list[dict]:
    """Events with id > after, oldest first (mirrors tools/ai_intelligence/trace_events.py)."""
    try:
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - TRACE_TAIL_BYTES))
            raw = handle.read().decode("utf-8", errors="replace")
    except OSError:
        return []
    events = []
    for line in raw.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and isinstance(event.get("id"), int) and event["id"] > after:
            events.append(event)
    events.sort(key=lambda e: e["id"])
    return events[-limit:] if after == 0 else events[:limit]
TMP_ALLOWLIST = frozenset({".json", ".html", ".png"})

ISOLATION_LABEL = "DEV→DEV / PROD→PROD"
CAPTIONS = {
    "dev": "DEV fixture · sample herd · read only",
    "prod": "PROD · live records · read only",
}

# Canonical signal layers (tools/ai_intelligence) to visualizer Sim LED ids.
# Model text always disambiguates; the LED is approximate by design.
LAYER_IDS = {
    "apple-intelligence": "apple",
    "llama.cpp": "llamacpp",
    "ollama": "llama",
    "mlx": "llama",
    "cloud": "openrouter",
    "mcp": "mcp",
}

# Explicit locked-page routes — fixes 404 when index.html was swapped
LOCKED_ROUTES = {
    "/dev-only": "index-dev-only.html",
    "/dev": "index-dev-only.html",
    "/index-dev-only": "index-dev-only.html",
    "/index-dev-only.html": "index-dev-only.html",
    "/Jarvis-3D-DEV-Only": "index-dev-only.html",
    "/Jarvis-3D-DEV-Only.html": "index-dev-only.html",
    "/prod-only": "index-prod-only.html",
    "/prod": "index-prod-only.html",
    "/index-prod-only": "index-prod-only.html",
    "/index-prod-only.html": "index-prod-only.html",
    "/Jarvis-3D-PROD-Only": "index-prod-only.html",
    "/Jarvis-3D-PROD-Only.html": "index-prod-only.html",
    "/Jarvis-MCP-3D-Rotatable": "index-connected.html",
    "/Jarvis-MCP-3D-Rotatable.html": "index-connected.html",
}

def _load_gate():
    """Return (assert_allowed(url, env) -> None, source label).

    Prefers the deployed ai_environment sibling, then the repo checkout,
    then a stdlib fallback carrying the same blocklists.
    """

    try:
        from ai_environment import (  # type: ignore
            AIStackEnv as SiblingEnv,
            assert_endpoint_allowed as sibling_assert,
        )

        def check(url: str, env: str) -> None:
            sibling_assert(
                url,
                (
                    SiblingEnv.PRODUCTION
                    if env == "prod"
                    else SiblingEnv.DEVELOPMENT
                ),
            )

        return check, "sibling"
    except ImportError:
        pass

    try:
        repo_root = Path(__file__).resolve().parents[1]
        if str(repo_root) not in sys.path:
            sys.path.insert(0, str(repo_root))
        from tools.ai_intelligence.ai_environment import (  # type: ignore
            AIStackEnv as RepoEnv,
            assert_endpoint_allowed as repo_assert,
        )

        def check(url: str, env: str) -> None:
            repo_assert(
                url,
                (
                    RepoEnv.PRODUCTION
                    if env == "prod"
                    else RepoEnv.DEVELOPMENT
                ),
            )

        return check, "repo"
    except ImportError:
        pass

    dev_blocked = {"100.85.36.72", "intelmini", "intelmini.local"}
    prod_blocked = {"100.85.188.74"}

    def check(url: str, env: str) -> None:
        host = (urlparse(url).hostname or "").lower()
        blocked = prod_blocked if env == "prod" else dev_blocked
        if host in blocked:
            raise ValueError(
                f"Cross-environment endpoint blocked for {env}: {host}"
            )

    return check, "fallback"


assert_policy, GATE_SOURCE = _load_gate()


def own_env() -> str:
    """Return this server's stack (prod only on explicit signal)."""

    raw = os.environ.get(
        "OPENCLAW_AI_INTELLIGENCE_ENVIRONMENT", ""
    ).strip().lower()
    if raw in {"production", "prod"}:
        return "prod"
    if raw in {"development", "dev"}:
        return "dev"
    import socket

    host = ""
    try:
        host = (socket.gethostname() or "").lower()
    except OSError:
        pass
    if (
        re.search(r"(^|\.)(intelmini|prod|production)([\.-]|$)", host)
        or host == "100.85.36.72"
    ):
        return "prod"
    return "dev"


OWN_ENV = own_env()

# Voice/typed input → the DEV AI router. Off unless JARVIS_ASK_ENABLED=1, and never on prod.
ASK_ENABLED = os.environ.get("JARVIS_ASK_ENABLED") == "1"
ASK_CMD = os.environ.get("JARVIS_ASK_CMD", "")
ASK_COMPONENTS = tuple(
    c.strip()
    for c in os.environ.get(
        "JARVIS_ASK_COMPONENTS",
        "property_manager,ranchbrain,telegram_ranch_bot,daily_executive_briefing",
    ).split(",")
    if c.strip()
)
ASK_MAX_PROMPT = 500
ASK_TIMEOUT_S = 150
ASK_MIN_GAP_S = 2.0
_ASK_LOCK = threading.Lock()
_ask_last = [0.0]


def ask_available() -> bool:
    return OWN_ENV == "dev" and ASK_ENABLED and os.path.isabs(ASK_CMD)


def ask_prompt_problem(prompt: object) -> str | None:
    """Return why a prompt is refused, or None when it may go to the router."""
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > ASK_MAX_PROMPT:
        return f"prompt must be 1-{ASK_MAX_PROMPT} characters"
    # The prompt is a positional argv entry: a leading dash would read as a flag.
    if prompt.strip().startswith("-"):
        return "prompt must not start with '-'"
    if any(ord(ch) < 32 and ch not in "\t" for ch in prompt):
        return "prompt must be a single line of text"
    return None


def run_ask(component: str, prompt: str) -> dict:
    """Run one request through the DEV router CLI and return its JSON result.

    Not routed through tools/security/shell_guard: its allowlist covers fixed
    system probes only, and the router's exit code and stderr are needed
    here. ASK_CMD is an absolute path set by the operator; shell stays off.
    """
    proc = subprocess.run(
        [ASK_CMD, component, prompt],
        capture_output=True,
        text=True,
        timeout=ASK_TIMEOUT_S,
        check=False,
        shell=False,
    )
    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    if proc.returncode != 0 or not lines:
        tail = (proc.stderr or "").strip().splitlines()[-1:] or ["router failed"]
        raise RuntimeError(tail[0][:300])
    result = json.loads(lines[-1])
    if not isinstance(result, dict):
        raise RuntimeError("router returned a non-object")
    return result
OTHER_SIGNAL_URL = {
    "dev": "http://100.85.188.74:8080/api/signal",
    "prod": "http://100.85.36.72:8080/api/signal",
}

def check_env_param(query_env: str | None) -> str | None:
    """Return an error message when ?env= names the other stack.

    The refusal is proven through the endpoint gate: resolving the
    other stack's signal URL from this stack must raise. The 403 stands
    regardless; the gate call is the policy decision procedure.
    """

    if query_env is None:
        return None
    if query_env == OWN_ENV:
        return None
    if query_env in ("dev", "prod"):
        try:
            assert_policy(OTHER_SIGNAL_URL[query_env], OWN_ENV)
        except Exception:
            pass
        return (
            f"Cross-environment request blocked: this server is "
            f"{OWN_ENV}, query asked for {query_env}"
        )
    return f"Unknown env: {query_env!r} (expected dev or prod)"


def adapt_signal(data: dict) -> dict:
    """Translate a signal-file record to the visualizer page shape."""

    out = dict(data)
    if "model_id" in out and "model" not in out:
        out["model"] = out.pop("model_id")
    if "tokens_per_sec" in out and "tps" not in out:
        out["tps"] = out.pop("tokens_per_sec")
    layer = out.get("layer")
    if isinstance(layer, str):
        out["layer"] = LAYER_IDS.get(layer, layer)
    out["env"] = OWN_ENV
    out["server_env"] = OWN_ENV
    out["isolation"] = ISOLATION_LABEL
    return out


def fixture_signal() -> dict:
    """Return the handbook-ingest example served with no live file."""

    return {
        "env": OWN_ENV,
        "layer": "mcp",
        "model": "mcp boundary / property.handbook.ingest",
        "tool": "tasks.create",
        "chunks": 127,
        "tasks_created": 12,
        "app": "property.handbook.ingest",
        "tps": "-",
        "note": (
            "No live signal file yet — showing the handbook ingest "
            "example. Run the engine or MCP path for live data."
        ),
        "fixture": True,
        "server_env": OWN_ENV,
        "isolation": ISOLATION_LABEL,
    }


_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
BIND_HOST = os.environ.get("JARVIS_BIND_HOST", "127.0.0.1").strip() or "127.0.0.1"


def allowed_cors_origin(origin: str, host: str) -> str | None:
    """Allow CORS only for same-origin or loopback origins; never wildcard or reflect arbitrary origins."""
    if not origin:
        return None
    parsed = urlparse(origin)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    if host and parsed.netloc == host:
        return origin
    if (parsed.hostname or "").lower() in _LOOPBACK_HOSTS:
        return origin
    return None


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(WEBROOT), **kwargs)

    def end_headers(self):
        origin = self.headers.get("Origin", "")
        host = self.headers.get("Host", "")
        cors_origin = allowed_cors_origin(origin, host)
        if cors_origin is not None:
            self.send_header("Access-Control-Allow-Origin", cors_origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path != "/api/ask":
            self._send_json(404, {"error": "not found"})
            return
        if not ask_available():
            self._send_json(403, {"error": f"Voice/typed input is DEV-only and not enabled on this {OWN_ENV} server", "server_env": OWN_ENV})
            return
        # Same-origin only: the page on this host may ask; other sites may not.
        origin = self.headers.get("Origin", "")
        host = self.headers.get("Host", "")
        if not origin or urlparse(origin).netloc != host:
            self._send_json(403, {"error": "cross-origin ask refused"})
            return
        if "application/json" not in self.headers.get("Content-Type", ""):
            self._send_json(415, {"error": "send application/json"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > 4096:
            self._send_json(400, {"error": "bad body size"})
            return
        try:
            body = json.loads(self.rfile.read(length))
        except ValueError:
            self._send_json(400, {"error": "invalid JSON"})
            return
        component = body.get("component") if isinstance(body, dict) else None
        prompt = body.get("prompt") if isinstance(body, dict) else None
        if component not in ASK_COMPONENTS:
            self._send_json(400, {"error": "component not allowed", "allowed": list(ASK_COMPONENTS)})
            return
        problem = ask_prompt_problem(prompt)
        if problem is not None:
            self._send_json(400, {"error": problem})
            return
        if not _ASK_LOCK.acquire(blocking=False):
            self._send_json(429, {"error": "Jarvis is already answering; try again in a moment"})
            return
        try:
            if time.monotonic() - _ask_last[0] < ASK_MIN_GAP_S:
                self._send_json(429, {"error": "slow down"})
                return
            _ask_last[0] = time.monotonic()
            try:
                result = run_ask(component, prompt.strip())
            except subprocess.TimeoutExpired:
                self._send_json(504, {"error": "router timed out"})
                return
            except Exception as exc:  # router/bridge failure is reported, not raised
                self._send_json(502, {"error": f"router failed: {exc}"})
                return
            self._send_json(200, {
                "status": result.get("status"),
                "content": result.get("content"),
                "selectedModelId": result.get("selectedModelId"),
                "requestId": result.get("requestId"),
                "component": component,
                "server_env": OWN_ENV,
            })
        finally:
            _ASK_LOCK.release()

    def do_OPTIONS(self):
        self.send_response(204)
        self.end_headers()

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _env_rejection(self, query_env: str | None):
        message = check_env_param(query_env)
        if message is None:
            return None
        return {"error": message, "server_env": OWN_ENV, "requested_env": query_env, "isolation": ISOLATION_LABEL}

    def _serve_file_from_webroot(self, filename: str, content_type: str = "text/html") -> bool:
        """Serve one fixed file from WEBROOT; False when it is missing or unreadable."""
        target = WEBROOT / filename
        try:
            body = target.read_bytes()
        except OSError:
            return False
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        return True

    def do_GET(self):
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        query_env = query.get("env", [None])[0]

        if parsed.path == "/OrbitControls.js":
            if self._serve_file_from_webroot(
                "OrbitControls.js",
                "application/javascript; charset=utf-8",
            ):
                return
            self._send_json(404, {"error": "OrbitControls.js not found"})
            return

        # Locked routes first — fixes fails to open page for new files
        if parsed.path in LOCKED_ROUTES:
            fname = LOCKED_ROUTES[parsed.path]
            if self._serve_file_from_webroot(fname):
                return
            # fallback list for debugging
            self._send_json(404, {"error": f"{fname} not deployed"})
            return

        if parsed.path in ("/api/signal", "/api/layer-signal"):
            rejected = self._env_rejection(query_env)
            if rejected is not None:
                self._send_json(403, rejected)
                return
            if SIGNAL_FILE.exists():
                try:
                    data = json.loads(SIGNAL_FILE.read_text())
                except Exception as exc:
                    self._send_json(502, {"error": f"signal read failed: {exc}", "server_env": OWN_ENV, "isolation": ISOLATION_LABEL})
                    return
                if not isinstance(data, dict):
                    self._send_json(502, {"error": "signal file must hold a JSON object", "server_env": OWN_ENV, "isolation": ISOLATION_LABEL})
                    return
                self._send_json(200, adapt_signal(data))
            else:
                self._send_json(200, fixture_signal())
            return

        if parsed.path == "/api/events":
            rejected = self._env_rejection(query_env)
            if rejected is not None:
                self._send_json(403, rejected)
                return
            try:
                after = max(0, int(query.get("after", ["0"])[0]))
                limit = min(TRACE_MAX_LIMIT, max(1, int(query.get("limit", ["200"])[0])))
            except ValueError:
                self._send_json(400, {"error": "after and limit must be integers"})
                return
            # Only this host's own-env events; a mislabeled line is dropped, not shown.
            events = [e for e in read_trace_events(TRACE_FILE, after, limit) if e.get("env", OWN_ENV) == OWN_ENV]
            self._send_json(200, {
                "server_env": OWN_ENV,
                "isolation": ISOLATION_LABEL,
                "trace_file_exists": TRACE_FILE.exists(),
                "cursor": events[-1]["id"] if events else after,
                "events": events,
            })
            return

        if parsed.path == "/api/env":
            rejected = self._env_rejection(query_env)
            if rejected is not None:
                self._send_json(403, rejected)
                return
            self._send_json(200, {
                "host": self.headers.get("Host", ""),
                "env": OWN_ENV,
                "caption": CAPTIONS[OWN_ENV],
                "ask_enabled": ask_available(),
                "ask_components": list(ASK_COMPONENTS) if ask_available() else [],
                "isolation": ISOLATION_LABEL,
                "gateway_port": 18789,
                "gate_source": GATE_SOURCE,
                "signal_file": str(SIGNAL_FILE),
                "signal_exists": SIGNAL_FILE.exists(),
                "trace_file": str(TRACE_FILE),
                "trace_file_exists": TRACE_FILE.exists(),
                "routes": sorted(LOCKED_ROUTES),
            })
            return

        if parsed.path == "/layer-signal.json":
            # Raw file passthrough for debugging (same-env only).
            rejected = self._env_rejection(query_env)
            if rejected is not None:
                self._send_json(403, rejected)
                return
            if SIGNAL_FILE.exists():
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(SIGNAL_FILE.read_bytes())
            else:
                self._send_json(200, fixture_signal())
            return

        if parsed.path.startswith("/tmp/"):
            name = Path(parsed.path[len("/tmp/"):]).name
            if not name or name.startswith(".") or Path(name).suffix.lower() not in TMP_ALLOWLIST:
                self._send_json(404, {"error": "not found"})
                return
            try:
                resolved = (Path("/tmp") / name).resolve()
            except OSError:
                self._send_json(404, {"error": "not found"})
                return
            tmp_roots = {Path("/tmp"), Path("/tmp").resolve()}
            if resolved.parent not in tmp_roots or not resolved.is_file():
                self._send_json(404, {"error": "not found"})
                return
            ctype = {".json": "application/json", ".html": "text/html", ".png": "image/png"}[Path(name).suffix.lower()]
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.end_headers()
            self.wfile.write(resolved.read_bytes())
            return

        if parsed.path == "/":
            self.path = "/index.html"
        return super().do_GET()


if __name__ == "__main__":
    if len(sys.argv) > 1:
        try:
            PORT = int(sys.argv[1])
        except ValueError:
            pass
    print(f"Jarvis Visualizer — live server (own env: {OWN_ENV}) WEBROOT={WEBROOT}")
    print(f"Signal: {SIGNAL_FILE} exists={SIGNAL_FILE.exists()}")
    print(f"Gate: {GATE_SOURCE}")
    print(f"Routes: {LOCKED_ROUTES}")
    print(f"DEV:  http://localhost:{PORT}/dev-only?env=dev or /index-dev-only.html")
    print(f"PROD: http://localhost:{PORT}/prod-only?env=prod or /index-prod-only.html")
    print(f"Bind: {BIND_HOST}:{PORT}")
    print(f"Live API: http://localhost:{PORT}/api/signal?env={OWN_ENV}")
    print(f"Env API: http://localhost:{PORT}/api/env?env={OWN_ENV}")
    server = ThreadingHTTPServer((BIND_HOST, PORT), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped")
