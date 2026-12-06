"""Tests for the Jarvis visualizer live server (isolation + adapter)."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import urlopen

APP_DIR = Path(__file__).resolve().parents[1]


def js_function(text: str, signature: str) -> str:
    at = text.find(signature)
    if at < 0:
        return ""
    start = text.find("{", at)
    if start < 0:
        return ""
    depth = 0
    for index in range(start, len(text)):
        char = text[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[at:index + 1]
    return ""


def load_server():
    spec = importlib.util.spec_from_file_location(
        "jarvis_web_server", APP_DIR / "server.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


server = load_server()
OWN = server.OWN_ENV
OTHER = "prod" if OWN == "dev" else "dev"


class LiveServerCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.httpd = ThreadingHTTPServer(
            ("127.0.0.1", 0), server.Handler
        )
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(
            target=cls.httpd.serve_forever, daemon=True
        )
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=5)

    def url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.port}{path}"

    def get(self, path: str):
        with urlopen(self.url(path)) as response:
            return (
                response.status,
                dict(response.headers),
                response.read(),
            )


class SignalApiTests(LiveServerCase):
    def test_missing_file_serves_handbook_fixture(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = str(Path(tmp) / "nope.json")
            with patch.object(server, "SIGNAL_FILE", Path(missing)):
                status, _, body = self.get(
                    f"/api/signal?env={OWN}"
                )
        payload = json.loads(body)
        self.assertEqual(status, 200)
        self.assertTrue(payload["fixture"])
        self.assertEqual(payload["layer"], "mcp")
        self.assertEqual(
            payload["model"], "mcp boundary / property.handbook.ingest"
        )
        self.assertEqual(payload["tool"], "tasks.create")
        self.assertEqual(payload["chunks"], 127)
        self.assertEqual(payload["tasks_created"], 12)
        self.assertEqual(payload["app"], "property.handbook.ingest")
        self.assertEqual(payload["tps"], "-")
        self.assertIn("note", payload)
        self.assertEqual(payload["server_env"], OWN)

    def test_adapter_adds_env_alias(self) -> None:
        canonical = {
            "layer": "ollama",
            "model_id": "ollama-hermes3-8b",
            "tokens_per_sec": None,
            "latency_ms": 100,
            "ok": True,
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "layer-signal.json"
            path.write_text(json.dumps(canonical))
            with patch.object(server, "SIGNAL_FILE", path):
                _, _, body = self.get(f"/api/signal?env={OWN}")
        payload = json.loads(body)
        self.assertEqual(payload["env"], OWN)
        self.assertEqual(payload["layer"], "llama")
        self.assertEqual(payload["model"], "ollama-hermes3-8b")
        self.assertIsNone(payload["tps"])

    def test_cross_env_refused(self) -> None:
        try:
            self.get(f"/api/signal?env={OTHER}")
        except HTTPError as exc:
            self.assertEqual(exc.code, 403)
            payload = json.loads(exc.read())
            self.assertIn("blocked", payload["error"].lower())
            self.assertEqual(payload["server_env"], OWN)
        else:
            self.fail("cross-env signal request was not refused")

    def test_unknown_env_refused(self) -> None:
        try:
            self.get("/api/signal?env=staging")
        except HTTPError as exc:
            self.assertEqual(exc.code, 403)
        else:
            self.fail("unknown env was not refused")

    def test_refusal_runs_through_gate(self) -> None:
        with patch.object(
            server, "assert_policy", wraps=server.assert_policy
        ) as gate:
            try:
                self.get(f"/api/signal?env={OTHER}")
            except HTTPError as exc:
                self.assertEqual(exc.code, 403)
        gate.assert_called_once()
        args, _ = gate.call_args
        self.assertIn("100.85.", args[0])
        self.assertEqual(args[1], OWN)

    def test_canonical_record_adapted(self) -> None:
        canonical = {
            "layer": "llama.cpp",
            "model_id": "llama-cpp-qwen3.5-9b",
            "provider_name": "llama.cpp",
            "latency_ms": 1200,
            "tokens_per_sec": 40.0,
            "ok": True,
            "request_id": "r1",
            "observed_at": "2026-11-02T00:00:00+00:00",
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "layer-signal.json"
            path.write_text(json.dumps(canonical))
            with patch.object(server, "SIGNAL_FILE", path):
                _, _, body = self.get(f"/api/signal?env={OWN}")
        payload = json.loads(body)
        self.assertEqual(payload["layer"], "llamacpp")
        self.assertEqual(payload["model"], "llama-cpp-qwen3.5-9b")
        self.assertEqual(payload["tps"], 40.0)
        self.assertEqual(payload["server_env"], OWN)
        self.assertEqual(payload["isolation"], "DEV→DEV / PROD→PROD")

    def test_page_shaped_record_passes_through(self) -> None:
        page = {
            "layer": "mcp",
            "model": "mcp boundary / finance.categorize",
            "tps": "-",
            "note": "Apple FM on-device finance classifier local only",
            "server_env": "wrong",
            "isolation": "wrong",
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "layer-signal.json"
            path.write_text(json.dumps(page))
            with patch.object(server, "SIGNAL_FILE", path):
                _, _, body = self.get("/api/signal")
        payload = json.loads(body)
        self.assertEqual(payload["layer"], "mcp")
        self.assertEqual(payload["tps"], "-")
        # Server stays authoritative for its own env.
        self.assertEqual(payload["server_env"], OWN)
        self.assertEqual(payload["isolation"], "DEV→DEV / PROD→PROD")

    def test_corrupt_file_is_502(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "layer-signal.json"
            path.write_text("{not json")
            with patch.object(server, "SIGNAL_FILE", path):
                try:
                    self.get(f"/api/signal?env={OWN}")
                except HTTPError as exc:
                    self.assertEqual(exc.code, 502)
                else:
                    self.fail("corrupt signal file was not rejected")

    def test_cors_header_restricted_to_loopback_and_same_origin(self) -> None:
        from urllib.request import Request

        with tempfile.TemporaryDirectory() as tmp:
            missing = str(Path(tmp) / "nope.json")
            with patch.object(server, "SIGNAL_FILE", Path(missing)):
                # No Origin header: no wildcard '*' emitted.
                _, bare_headers, _ = self.get("/api/signal")
                bare = {k.lower(): v for k, v in bare_headers.items()}
                self.assertNotIn("access-control-allow-origin", bare)

                # Loopback Origin: allowed and echoed with Vary: Origin.
                loopback_origin = f"http://127.0.0.1:{self.port}"
                req_ok = Request(self.url("/api/signal"), headers={"Origin": loopback_origin})
                with urlopen(req_ok) as res:
                    ok_headers = {k.lower(): v for k, v in res.headers.items()}
                self.assertEqual(ok_headers.get("access-control-allow-origin"), loopback_origin)
                self.assertEqual(ok_headers.get("vary"), "Origin")

                # Arbitrary untrusted Origin: refused (not reflected).
                req_bad = Request(self.url("/api/signal"), headers={"Origin": "https://evil.example"})
                with urlopen(req_bad) as res:
                    bad_headers = {k.lower(): v for k, v in res.headers.items()}
                self.assertNotIn("access-control-allow-origin", bad_headers)

        self.assertEqual(server.BIND_HOST, "127.0.0.1")


class EnvApiTests(LiveServerCase):
    def test_env_reports_own_stack(self) -> None:
        _, _, body = self.get(f"/api/env?env={OWN}")
        payload = json.loads(body)
        self.assertEqual(payload["env"], OWN)
        self.assertIn("DEV", payload["caption"])
        if OWN == "dev":
            self.assertIn("fixture", payload["caption"])
        self.assertEqual(payload["isolation"], "DEV→DEV / PROD→PROD")
        self.assertIn("signal_exists", payload)
        self.assertIn(payload["gate_source"], ("sibling", "repo", "fallback"))

    def test_env_cross_refused(self) -> None:
        try:
            self.get(f"/api/env?env={OTHER}")
        except HTTPError as exc:
            self.assertEqual(exc.code, 403)
        else:
            self.fail("cross-env env request was not refused")


class TmpStaticTests(LiveServerCase):
    def test_serves_allowlisted_tmp_file(self) -> None:
        name = "viz-probe-allowlisted.json"
        target = Path("/tmp") / name
        target.write_text('{"probe": true}')
        self.addCleanup(
            lambda: target.unlink(missing_ok=True)
        )
        status, headers, body = self.get(f"/tmp/{name}")
        ctype = {k.lower(): v for k, v in headers.items()}
        self.assertEqual(status, 200)
        self.assertEqual(ctype["content-type"], "application/json")
        self.assertEqual(json.loads(body), {"probe": True})

    def test_rejects_traversal_hidden_and_suffix(self) -> None:
        for path in (
            "/tmp/../viz-probe-allowlisted.json",
            "/tmp/.hidden.json",
            "/tmp/viz-probe.sh",
            "/tmp/",
        ):
            try:
                self.get(path)
            except HTTPError as exc:
                self.assertEqual(exc.code, 404, path)
            else:
                self.fail(f"{path} was served")

    def test_rejects_symlink_escape(self) -> None:
        link = Path("/tmp") / "viz-probe-link.json"
        outside = Path("/tmp") / "viz-probe-outside-dir"
        outside.mkdir(exist_ok=True)
        secret = outside / "secret.json"
        secret.write_text("{}")
        try:
            if link.exists() or link.is_symlink():
                link.unlink()
            link.symlink_to(secret)
            try:
                self.get("/tmp/viz-probe-link.json")
            except HTTPError as exc:
                self.assertEqual(exc.code, 404)
            else:
                self.fail("symlink escape was served")
        finally:
            link.unlink(missing_ok=True)
            secret.unlink(missing_ok=True)
            outside.rmdir()


class RootTests(LiveServerCase):
    def test_root_serves_page(self) -> None:
        status, headers, body = self.get("/")
        ctype = {k.lower(): v for k, v in headers.items()}
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype["content-type"])
        self.assertTrue(len(body) > 1000)


class ArtifactTests(LiveServerCase):
    def test_rotatable_alias_serves_live_page(self) -> None:
        status, headers, body = self.get("/Jarvis-MCP-3D-Rotatable")
        ctype = {k.lower(): v for k, v in headers.items()}
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype["content-type"])
        self.assertNotIn("access-control-allow-origin", ctype)
        expected = (
            Path(server.WEBROOT) / "index-connected.html"
        ).read_bytes()
        self.assertEqual(body, expected)

    def test_rotatable_missing_is_404(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(
                server, "WEBROOT", Path(tmp)
            ):
                try:
                    self.get("/Jarvis-MCP-3D-Rotatable")
                except HTTPError as exc:
                    self.assertEqual(exc.code, 404)
                else:
                    self.fail("missing artifact was served")


if __name__ == "__main__":
    unittest.main()


class EventsApiTests(LiveServerCase):
    def write_events(self, tmp: str, events: list[dict]) -> Path:
        path = Path(tmp) / "trace.jsonl"
        path.write_text("".join(json.dumps(e) + "\n" for e in events))
        return path

    def test_missing_trace_is_empty_not_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(server, "TRACE_FILE", Path(tmp) / "none.jsonl"):
                status, _, body = self.get(f"/api/events?env={OWN}")
        payload = json.loads(body)
        self.assertEqual(status, 200)
        self.assertEqual(payload["events"], [])
        self.assertFalse(payload["trace_file_exists"])

    def test_cursor_and_own_env_filter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write_events(tmp, [
                {"id": 1, "kind": "request.start", "env": OWN},
                {"id": 2, "kind": "route.decided", "env": OTHER},
                {"id": 3, "kind": "request.end", "env": OWN},
            ])
            with patch.object(server, "TRACE_FILE", path):
                _, _, body = self.get(f"/api/events?env={OWN}")
                payload = json.loads(body)
                self.assertEqual([e["id"] for e in payload["events"]], [1, 3])
                self.assertEqual(payload["cursor"], 3)
                _, _, body = self.get(f"/api/events?env={OWN}&after=1")
                self.assertEqual([e["id"] for e in json.loads(body)["events"]], [3])

    def test_events_cross_env_refused(self) -> None:
        with self.assertRaises(HTTPError) as ctx:
            self.get(f"/api/events?env={OTHER}")
        self.assertEqual(ctx.exception.code, 403)

    def test_bad_cursor_is_400(self) -> None:
        with self.assertRaises(HTTPError) as ctx:
            self.get(f"/api/events?env={OWN}&after=abc")
        self.assertEqual(ctx.exception.code, 400)


class AskApiTests(LiveServerCase):
    def post(self, body: object, origin: str | None = "same", ctype: str = "application/json"):
        from urllib.request import Request

        data = json.dumps(body).encode()
        req = Request(self.url("/api/ask"), data=data, method="POST")
        req.add_header("Content-Type", ctype)
        if origin == "same":
            req.add_header("Origin", f"http://127.0.0.1:{self.port}")
        elif origin:
            req.add_header("Origin", origin)
        try:
            with urlopen(req) as res:
                return res.status, json.loads(res.read())
        except HTTPError as exc:
            return exc.code, json.loads(exc.read())

    def enabled(self, cmd: str):
        server._ask_last[0] = 0.0
        return patch.multiple(server, OWN_ENV="dev", ASK_ENABLED=True, ASK_CMD=cmd)

    def fake_router(self, tmp: str, script: str) -> str:
        path = Path(tmp) / "fake-ask"
        path.write_text("#!/bin/sh\n" + script)
        path.chmod(0o755)
        return str(path)

    def test_disabled_by_default(self) -> None:
        with patch.object(server, "ASK_ENABLED", False):
            status, body = self.post({"component": "ranchbrain", "prompt": "hi"})
        self.assertEqual(status, 403)
        self.assertIn("DEV-only", body["error"])

    def test_never_on_prod(self) -> None:
        with patch.multiple(server, OWN_ENV="prod", ASK_ENABLED=True, ASK_CMD="/bin/true"):
            status, _ = self.post({"component": "ranchbrain", "prompt": "hi"})
        self.assertEqual(status, 403)

    def test_cross_origin_refused(self) -> None:
        with self.enabled("/bin/true"):
            status, body = self.post({"component": "ranchbrain", "prompt": "hi"}, origin="http://evil.example")
            self.assertEqual(status, 403)
            status, _ = self.post({"component": "ranchbrain", "prompt": "hi"}, origin=None)
            self.assertEqual(status, 403)

    def test_flag_like_and_multiline_prompts_refused(self) -> None:
        with self.enabled("/bin/true"):
            status, body = self.post({"component": "ranchbrain", "prompt": "--help"})
            self.assertEqual(status, 400)
            self.assertIn("'-'", body["error"])
            status, _ = self.post({"component": "ranchbrain", "prompt": "a\nb"})
            self.assertEqual(status, 400)

    def test_relative_ask_cmd_disables_ask(self) -> None:
        with self.enabled("fake-ask"):
            status, _ = self.post({"component": "ranchbrain", "prompt": "hi"})
        self.assertEqual(status, 403)

    def test_env_does_not_expose_webroot(self) -> None:
        _, _, raw = self.get(f"/api/env?env={OWN}")
        info = json.loads(raw)
        for key in ("webroot", "webroot_candidates", "html_files"):
            self.assertNotIn(key, info)
        self.assertIn("/dev-only", info["routes"])
        self.assertNotIn("/stack", info["routes"])

    def test_validation(self) -> None:
        with self.enabled("/bin/true"):
            self.assertEqual(self.post({"component": "nope", "prompt": "hi"})[0], 400)
            self.assertEqual(self.post({"component": "ranchbrain", "prompt": ""})[0], 400)
            self.assertEqual(self.post({"component": "ranchbrain", "prompt": "x" * 501})[0], 400)
            self.assertEqual(self.post({"component": "ranchbrain", "prompt": "hi"}, ctype="text/plain")[0], 415)

    def test_success_passes_router_result(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cmd = self.fake_router(
                tmp,
                'echo "warning on stderr" >&2\n'
                'printf \'{"status":"success","content":"Check the float valve.","selectedModelId":"ollama-hermes3-8b","requestId":"r1"}\\n\'\n',
            )
            with self.enabled(cmd):
                status, body = self.post({"component": "ranchbrain", "prompt": "well pump?"})
        self.assertEqual(status, 200)
        self.assertEqual(body["content"], "Check the float valve.")
        self.assertEqual(body["selectedModelId"], "ollama-hermes3-8b")

    def test_router_failure_is_502(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cmd = self.fake_router(tmp, 'echo "bridge failed: db down" >&2\nexit 1\n')
            with self.enabled(cmd):
                status, body = self.post({"component": "ranchbrain", "prompt": "hi"})
        self.assertEqual(status, 502)
        self.assertIn("db down", body["error"])

    def test_one_at_a_time(self) -> None:
        with self.enabled("/bin/true"):
            self.assertTrue(server._ASK_LOCK.acquire(blocking=False))
            try:
                status, _ = self.post({"component": "ranchbrain", "prompt": "hi"})
            finally:
                server._ASK_LOCK.release()
        self.assertEqual(status, 429)

    def test_env_reports_ask(self) -> None:
        with self.enabled("/bin/true"):
            _, _, raw = self.get(f"/api/env?env={OWN}")
        info = json.loads(raw)
        if OWN == "dev":
            self.assertTrue(info["ask_enabled"])
            self.assertIn("ranchbrain", info["ask_components"])


class ThreeDSlabContractTests(LiveServerCase):
    def test_root_index_preserves_eight_slabs_and_safari_umd(self) -> None:
        status, _, body = self.get("/")
        text = body.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertIn("three@0.160.0/build/three.min.js", text)
        self.assertNotIn("importmap", text)
        self.assertNotIn("esm.sh", text)
        for slab_id in ("app", "apple", "router", "llama", "llamacpp", "mcp", "openrouter", "vector"):
            self.assertIn(f'id:"{slab_id}"', text)
        for scenario_key in (
            "lease",
            "triage",
            "rent",
            "tenant",
            "handbook",
            "finance",
            "finance_report",
            "livestock",
            "herd",
            "pasture",
        ):
            self.assertIn(f"{scenario_key}:{{label:", text)
        self.assertNotIn("babel", text.lower())
        for inspector_id in ("livePanel", "selLine", "modelLine", "runtimeLine", "vramLine", "tpsLine", "ledLine", "toolLine", "chunksLine", "appLine", "lastPrompt"):
            self.assertIn(f'id="{inspector_id}"', text)
        self.assertIn("foldTraceEvents", text)
        self.assertIn("/api/events", text)

    def test_voice_visualizer_and_listen_control(self) -> None:
        status, _, body = self.get("/")
        text = body.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertIn('id="voiceViz" class="idle" data-state="idle"', text)
        self.assertIn('<div class="voice-label" id="voiceLabel"></div>', text)
        self.assertIn('id="listenBtn"', text)
        self.assertIn("z-index:1;pointer-events:none", text)
        self.assertIn(".hud{position:fixed;z-index:5;", text)
        self.assertIn('if(voiceRec) return "listening";', text)
        self.assertIn('if(voiceUtt) return "speaking";', text)
        self.assertIn(
            'label.textContent=shown==="listening"?"LISTENING":(shown==="speaking"?"SPEAKING":"");',
            text,
        )
        self.assertIn('btn.setAttribute("aria-pressed",shown==="listening"?"true":"false");', text)
        self.assertIn("utt.onend=finishUtter;", text)
        self.assertIn("utt.onerror=finishUtter;", text)
        self.assertIn("stopSpeaking:stopSpeaking", text)
        self.assertIn("window.SpeechRecognition||window.webkitSpeechRecognition", text)
        self.assertIn('getElementById("listenBtn").addEventListener("click",beginListen)', text)
        self.assertIn("window.JarvisVoice.stopSpeaking();", text)
        self.assertIn("@media (prefers-reduced-motion: reduce)", text)
        self.assertIn(
            "#voiceViz.listening .circuit,#voiceViz.speaking .circuit{animation:none;opacity:0;filter:none}",
            text,
        )
        self.assertIn(
            "#voiceViz.listening .voice-label,#voiceViz.speaking .voice-label{opacity:1}",
            text,
        )
        self.assertIn("window.JarvisVoice", text)
        self.assertIn("three@0.160.0/build/three.min.js", text)
        self.assertNotIn("importmap", text)
        self.assertNotIn("esm.sh", text)
        self.assertNotIn("babel", text.lower())

    def test_orbit_controls_drag_zoom_pan_without_404(self) -> None:
        status, headers, body = self.get("/OrbitControls.js")
        ctype = {key.lower(): value for key, value in headers.items()}
        self.assertEqual(status, 200)
        self.assertIn("javascript", ctype["content-type"])
        disk = (APP_DIR / "OrbitControls.js").read_bytes()
        self.assertEqual(body, disk)
        self.assertIn("THREE.OrbitControls", body.decode("utf-8"))

        page_status, _, page = self.get("/")
        page_text = page.decode("utf-8")
        self.assertEqual(page_status, 200)
        self.assertIn('src="/OrbitControls.js"', page_text)
        self.assertNotIn(
            "https://unpkg.com/three@0.160.0/examples/js/controls/OrbitControls.js",
            page_text,
        )
        self.assertIn(
            'if (typeof THREE !== "undefined" && typeof THREE.OrbitControls !== "function")',
            page_text,
        )
        self.assertIn('id="voiceViz"', page_text)
        for slab_id in ("app", "apple", "router", "llama", "llamacpp", "mcp", "openrouter", "vector"):
            self.assertIn(f'id:"{slab_id}"', page_text)

        dashboard = APP_DIR.parent.parent / "tools" / "dashboard" / "app.py"
        dashboard_text = dashboard.read_text(encoding="utf-8")
        self.assertIn('@app.route("/OrbitControls.js")', dashboard_text)
        self.assertIn('apps" / "jarvis-web" / "OrbitControls.js"', dashboard_text)

        probe = r"""
const fs = require("fs");
const vm = require("vm");
function Vec(x, y, z) { this.x = x || 0; this.y = y || 0; this.z = z || 0; }
Vec.prototype.set = function (x, y, z) { this.x = x; this.y = y; this.z = z; return this; };
Vec.prototype.clone = function () { return new Vec(this.x, this.y, this.z); };
function dist(a, b) { return Math.hypot(a.x - b.x, a.y - b.y, a.z - b.z); }
const context = { console, THREE: { Vector3: Vec } };
context.window = context;
context.globalThis = context;
vm.createContext(context);
vm.runInContext(fs.readFileSync(process.env.ORBIT_SRC, "utf8"), context, { filename: "OrbitControls.js" });
const camera = { position: new Vec(7, 3.5, 9), look: null, lookAt(target) { this.look = { x: target.x, y: target.y, z: target.z }; } };
const listeners = {};
const el = {
  clientWidth: 800, clientHeight: 600, style: {},
  getBoundingClientRect() { return { width: 800, height: 600 }; },
  setPointerCapture() {}, releasePointerCapture() {},
  addEventListener(type, fn) { (listeners[type] || (listeners[type] = [])).push(fn); },
};
function fire(type, event) { (listeners[type] || []).forEach((fn) => fn(event)); }
function settle(controls) { for (let i = 0; i < 80; i += 1) controls.update(); }
const controls = new context.THREE.OrbitControls(camera, el);
if (typeof controls.update !== "function" || !controls.target || typeof controls.target.set !== "function") process.exit(2);
controls.enableDamping = true;
controls.dampingFactor = 0.08;
controls.minDistance = 4;
controls.maxDistance = 40;
controls.enablePan = true;
controls.target.set(0, 0, 0);
const boot = camera.position.clone();
controls.update();
fire("pointerdown", { pointerId: 1, button: 0, clientX: 100, clientY: 100, shiftKey: false });
fire("pointermove", { pointerId: 1, button: 0, clientX: 320, clientY: 40, shiftKey: false });
fire("pointerup", { pointerId: 1, button: 0, clientX: 320, clientY: 40, shiftKey: false });
settle(controls);
const dragged = dist(camera.position, boot) > 0.2;
const beforeZoom = Math.hypot(camera.position.x, camera.position.y, camera.position.z);
fire("wheel", { deltaY: 600, preventDefault() {} });
settle(controls);
const afterZoom = Math.hypot(camera.position.x, camera.position.y, camera.position.z);
const zoomed = Math.abs(afterZoom - beforeZoom) > 0.2 && afterZoom <= 40.001 && afterZoom >= 4;
const targetBefore = controls.target.clone();
const camBefore = camera.position.clone();
fire("pointerdown", { pointerId: 2, button: 2, clientX: 200, clientY: 200, shiftKey: false });
fire("pointermove", { pointerId: 2, button: 2, clientX: 360, clientY: 260, shiftKey: false });
fire("pointerup", { pointerId: 2, button: 2, clientX: 360, clientY: 260, shiftKey: false });
settle(controls);
const panned = dist(controls.target, targetBefore) > 0.05 && dist(camera.position, camBefore) > 0.05;
function spin(sequence) {
  const cam = { position: new Vec(6.8, 2.4, 8.8), look: null, lookAt(target) { this.look = { x: target.x, y: target.y, z: target.z }; } };
  const box = {};
  const node = {
    clientWidth: 800, clientHeight: 600, style: {},
    getBoundingClientRect() { return { width: 800, height: 600 }; },
    setPointerCapture() {}, releasePointerCapture() {},
    addEventListener(type, fn) { (box[type] || (box[type] = [])).push(fn); },
  };
  const ctl = new context.THREE.OrbitControls(cam, node);
  ctl.enableDamping = false;
  ctl.target.set(0, -0.3, 0);
  ctl.update();
  const before = cam.position.clone();
  sequence.forEach((step) => (box[step[0]] || []).forEach((fn) => fn(step[1])));
  ctl.update();
  return { position: cam.position.clone(), moved: dist(cam.position, before) };
}
const drag = [
  ["down", { pointerId: 9, button: 0, clientX: 100, clientY: 100, shiftKey: false }],
  ["move", { pointerId: 9, button: 0, clientX: 280, clientY: 40, shiftKey: false }],
  ["up", { pointerId: 9, button: 0, clientX: 280, clientY: 40, shiftKey: false }],
];
const pointerOnly = spin(drag.map((step) => ["pointer" + step[0], step[1]]));
const mouseOnly = spin(drag.map((step) => ["mouse" + step[0], step[1]]));
const both = spin(drag.flatMap((step) => [["pointer" + step[0], step[1]], ["mouse" + step[0], step[1]]]));
const singleRotate = pointerOnly.moved > 0.2 && mouseOnly.moved > 0.2 && dist(mouseOnly.position, pointerOnly.position) < 1e-6 && dist(both.position, pointerOnly.position) < 1e-6;
if (!dragged || !zoomed || !panned || !camera.look || !singleRotate) {
  console.error(JSON.stringify({ dragged, zoomed, panned, beforeZoom, afterZoom, look: camera.look, pointerOnly, mouseOnly, both }));
  process.exit(1);
}
"""
        result = subprocess.run(
            ["node", "-e", probe],
            check=False,
            capture_output=True,
            text=True,
            env={"ORBIT_SRC": str(APP_DIR / "OrbitControls.js"), "PATH": os.environ.get("PATH", "")},
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_locked_routes_use_local_orbit_controls(self) -> None:
        broken = "https://unpkg.com/three@0.160.0/examples/js/controls/OrbitControls.js"
        fallback = 'if (typeof THREE !== "undefined" && typeof THREE.OrbitControls !== "function")'
        pages = {}
        for path in (
            "/dev-only",
            "/Jarvis-3D-DEV-Only",
            "/prod-only",
            "/Jarvis-3D-PROD-Only",
            "/Jarvis-MCP-3D-Rotatable",
        ):
            status, _, body = self.get(path)
            text = body.decode("utf-8")
            pages[path] = text
            self.assertEqual(status, 200, path)
            self.assertIn('src="/OrbitControls.js"', text)
            self.assertIn(fallback, text)
            self.assertIn("THREE.OrbitControls = OrbitControls", text)
            self.assertNotIn(broken, text)
            self.assertIn("three@0.160.0/build/three.min.js", text)
            self.assertNotIn("importmap", text)
            self.assertNotIn("esm.sh", text)
            self.assertNotIn("babel", text.lower())

        dev = pages["/dev-only"]
        self.assertEqual(dev, pages["/Jarvis-3D-DEV-Only"])
        self.assertIn("const ENV='dev'", dev)
        self.assertIn("127.0.0.1:18080", dev)
        self.assertIn("100.85.188.74:8080", dev)
        self.assertNotIn("100.85.36.72", dev)
        self.assertNotIn("intelmini.local", dev)
        for slab_id in ("apple", "router", "openrouter", "llamacpp", "llama", "mcp", "vector", "app"):
            self.assertIn(f"id:'{slab_id}'", dev)
        for scenario_id in (
            "lease",
            "triage",
            "rent",
            "tenant",
            "handbook",
            "categorize",
            "pl",
            "vet",
            "herd",
            "pasture",
        ):
            self.assertIn(f"id:'{scenario_id}'", dev)

        prod = pages["/prod-only"]
        self.assertEqual(prod, pages["/Jarvis-3D-PROD-Only"])
        self.assertIn("const ENV='prod'", prod)
        self.assertIn("127.0.0.1:18081", prod)
        self.assertIn("100.85.36.72:8080", prod)
        self.assertIn("intelmini.local:8080", prod)
        self.assertNotIn("100.85.188.74", prod)
        for slab_id in ("apple", "router", "openrouter", "llamacpp", "llama", "mcp", "vector", "app"):
            self.assertIn(f"id:'{slab_id}'", prod)
        for scenario_id in (
            "lease",
            "triage",
            "rent",
            "tenant",
            "handbook",
            "categorize",
            "pl",
            "vet",
            "herd",
            "pasture",
        ):
            self.assertIn(f"id:'{scenario_id}'", prod)

        rotatable = pages["/Jarvis-MCP-3D-Rotatable"]
        self.assertIn('id="voiceViz"', rotatable)
        self.assertIn('id="listenBtn"', rotatable)
        self.assertIn("window.JarvisVoice", rotatable)
        self.assertIn("foldTraceEvents", rotatable)
        self.assertIn("/api/events", rotatable)
        for slab_id in ("app", "apple", "router", "llama", "llamacpp", "mcp", "openrouter", "vector"):
            self.assertIn(f'id:"{slab_id}"', rotatable)
        for scenario_key in (
            "lease",
            "triage",
            "rent",
            "tenant",
            "handbook",
            "finance",
            "finance_report",
            "livestock",
            "herd",
            "pasture",
        ):
            self.assertIn(f"{scenario_key}:{{label:", rotatable)

    def test_raised_camera_target_and_persistent_pan(self) -> None:
        main_pages = {
            "/": self.get("/")[2].decode("utf-8"),
            "/Jarvis-MCP-3D-Rotatable": self.get("/Jarvis-MCP-3D-Rotatable")[2].decode("utf-8"),
        }
        for path, text in main_pages.items():
            self.assertIn(
                "var SLAB_W=3.2, SLAB_H=0.16, SLAB_D=1.8, SLAB_GAP=0.92, TOP_Y=4.5;",
                text,
                path,
            )
            self.assertIn("var DEFAULT_TARGET_Y=1.1;", text, path)
            self.assertIn("controls.target.set(0,DEFAULT_TARGET_Y,0);", text, path)
            self.assertIn("camera.position.set(5.4, 2.3, 10.4);", text, path)
            self.assertIn("#voiceViz{position:fixed;left:50%;top:40%;", text, path)
            self.assertIn('g.font="700 28px -apple-system,system-ui,sans-serif"; g.fillText(lines[0]||"",256,52);', text, path)
            self.assertIn('g.font="500 20px -apple-system,system-ui,sans-serif"; g.fillText(lines[1]||"",256,86);', text, path)
            self.assertIn("textSprite([layer.name,layer.sub],layer.color,[2.35,0.58,1]);", text, path)
            self.assertIn('textSprite([layer.model+" · "+layer.tps+" t/s",""], "#94a3b8", [2.1,0.52,1]);', text, path)
            self.assertIn("labels[si].position.set(fx * (SLAB_D * 0.35), s.y + SLAB_H * 0.5 + 0.25, fz * (SLAB_D * 0.35));", text, path)
            self.assertIn("tags[si].position.set(fx * (SLAB_D * 0.54), s.y - SLAB_H * 0.5 - 0.16, fz * (SLAB_D * 0.54));", text, path)
            self.assertIn('id="speakToggle" type="checkbox" checked', text, path)
            self.assertIn('setTimeout(function(){start("handbook","");}, 300);', text, path)
            self.assertIn("function runScenario(key)", text, path)
            self.assertIn('start(key,"");', text, path)
            self.assertIn("maybeSpeak(run.prompt, key);", text, path)
            self.assertIn("askDev(run.prompt, false, key)", text, path)
            self.assertIn("if(window.speechSynthesis && window.speechSynthesis.paused) window.speechSynthesis.resume();", text, path)
            self.assertIn('maybeSpeak(transcript, "", true);', text, path)
            self.assertIn('var names=["Daniel","Arthur","Oliver","Samantha"];', text, path)
            self.assertIn("utt.rate=1.0;", text, path)
            self.assertIn("utt.volume=1.0;", text, path)
            self.assertIn("window.speechSynthesis.onvoiceschanged", text, path)
            self.assertIn("Riverview Ranch Handbook ingested: 48 pages parsed into 127 vector chunks and 12 tasks created.", text, path)
            start = js_function(text, "function start(scenarioId,custom)")
            self.assertIn("Sim.buildRun(scenarioId,custom,toggles)", start, path)
            self.assertNotIn("selectedId", start, path)
            animate = js_function(text, "function animate()")
            self.assertIn("controls.update();", animate, path)
            self.assertNotIn("controls.target.set", animate, path)
            click = js_function(text, "function onClick(e)")
            self.assertIn("if(downPos && Math.hypot(e.clientX-downPos.x, e.clientY-downPos.y)>5) return;", click, path)
            self.assertNotIn("controls.target", click, path)
            self.assertIn('canvas.addEventListener("pointerdown",function(e){downPos={x:e.clientX,y:e.clientY};});', text, path)
            self.assertIn('canvas.addEventListener("mousedown",function(e){downPos={x:e.clientX,y:e.clientY};});', text, path)
            self.assertIn("var sawPointer = false;", text, path)
            self.assertIn("if (sawPointer) return;", text, path)
            self.assertNotIn('selectedId="apple"', text, path)
            self.assertNotIn("selectedId = \"apple\"", text, path)

        locked_pages = {
            "/dev-only": self.get("/dev-only")[2].decode("utf-8"),
            "/prod-only": self.get("/prod-only")[2].decode("utf-8"),
        }
        for path, text in locked_pages.items():
            self.assertIn(
                "const TOP_Y=4.5,GAP=0.92,BOX_W=3.2,BOX_H=0.16,BOX_D=1.8;",
                text,
                path,
            )
            self.assertIn("controls.target.set(0,-0.3,0);", text, path)
            self.assertIn("camera.position.set(5.2,2.2,6.2);", text, path)
            self.assertIn("var sawPointer = false;", text, path)
            self.assertIn("if (sawPointer) return;", text, path)
            animate = js_function(text, "function animate()")
            self.assertIn("controls.update();", animate, path)
            self.assertNotIn("controls.target.set", animate, path)
            self.assertNotIn("selectedId", animate, path)
            self.assertNotIn('selectedId="apple"', text, path)

    def test_run_and_listen_use_dev_ask(self) -> None:
        pages = {
            "index.html": (APP_DIR / "index.html").read_text(encoding="utf-8"),
            "index-connected.html": (APP_DIR / "index-connected.html").read_text(encoding="utf-8"),
        }
        served = {
            "index.html": self.get("/")[2].decode("utf-8"),
            "index-connected.html": self.get("/Jarvis-MCP-3D-Rotatable")[2].decode("utf-8"),
        }
        for name, text in pages.items():
            self.assertEqual(text, served[name], name)
            run_custom = js_function(text, "function runCustom()")
            begin = js_function(text, "function beginListen()")
            ask = js_function(text, "function askDev(prompt, forceSpeak, scenarioId)")
            component = js_function(text, "function askComponent(scenarioId)")
            scenario = js_function(text, "function runScenario(key)")
            self.assertIn('fetch("/api/ask"', ask, name)
            self.assertIn('return "property_manager"', component, name)
            self.assertIn('return "ranchbrain"', component, name)
            self.assertIn("askComponent(scenarioId)", ask, name)
            self.assertIn("if(!scenarioId) start(null, prompt);", ask, name)
            self.assertIn("selectedModelId", ask, name)
            self.assertIn("data.content", ask, name)
            self.assertIn("JarvisVoice.speak", ask, name)
            self.assertIn('maybeSpeak(prompt, scenarioId||"", forceSpeak)', ask, name)
            self.assertIn('getElementById("modelLine")', ask, name)
            self.assertIn('getElementById("detailGrid")', ask, name)
            self.assertIn('"Model · "', ask, name)
            self.assertIn('start(key,"");', scenario, name)
            self.assertIn("askDev(run.prompt, false, key)", scenario, name)
            self.assertIn("maybeSpeak(run.prompt, key)", scenario, name)
            self.assertIn('env==="dev"', run_custom, name)
            self.assertIn("askDev(v, false)", run_custom, name)
            self.assertIn("start(null,v)", run_custom, name)
            self.assertIn("maybeSpeak(v)", run_custom, name)
            self.assertIn("askDev(transcript, true)", begin, name)
            self.assertIn('maybeSpeak(transcript, "", true);', begin, name)
            self.assertIn('getElementById("lastPrompt")', ask, name)
            self.assertIn('getElementById("bottomPrompt")', ask, name)
            self.assertIn('getElementById("traceLog")', ask, name)

        probe = r"""
const fs = require("fs");
const vm = require("vm");
function extract(source, signature) {
  const at = source.indexOf(signature);
  if (at < 0) return "";
  const open = source.indexOf("{", at);
  let depth = 0;
  for (let i = open; i < source.length; i += 1) {
    if (source[i] === "{") depth += 1;
    else if (source[i] === "}") { depth -= 1; if (depth === 0) return source.slice(at, i + 1); }
  }
  return "";
}
function el(className) {
  const classes = new Set(className ? className.split(/\s+/).filter(Boolean) : []);
  const listeners = {};
  return {
    value: "", textContent: "", checked: false, listeners, scrollTop: 0, scrollHeight: 20, children: [],
    classList: { add(n){ classes.add(n); }, remove(){ for (let i = 0; i < arguments.length; i += 1) classes.delete(arguments[i]); } },
    setAttribute() {}, getAttribute() { return null; },
    addEventListener(type, fn) { listeners[type] = fn; },
    appendChild(node) { this.children.push(node); },
  };
}
function drain() {
  return new Promise((resolve) => setImmediate(resolve)).then(() => new Promise((resolve) => setImmediate(resolve)));
}
async function prove(name, text) {
  const engine = text.match(/window\.JarvisSim = (\(function[\s\S]*?\}\)\(\));/);
  const Sim = (0, eval)(engine[1]);
  const bootAt = text.indexOf("var voiceRec = false;");
  const paintAt = text.indexOf("paintVoice();", text.indexOf("window.JarvisVoice=", bootAt));
  const listenAt = text.indexOf("function beginListen(){");
  const bind = 'document.getElementById("listenBtn").addEventListener("click",beginListen);';
  const listenEnd = text.indexOf(bind, listenAt);
  const calls = [];
  const queued = [];
  const starts = [];
  const recs = [];
  let fetchImpl = () => { throw new Error("unused"); };
  function SpeechRec() {}
  SpeechRec.prototype.start = function () { recs.push(this); };
  SpeechRec.prototype.abort = function () {};
  const els = { voiceViz: el("idle"), voiceLabel: el(""), listenBtn: el(""), customInput: el(""), speakToggle: el(""), traceLog: el(""), lastPrompt: el(""), bottomPrompt: el(""), modelLine: { textContent: "" }, appLine: { textContent: "" }, detailGrid: { children: [], replaceChildren(node) { this.children = node ? [node] : []; }, appendChild(node) { this.children.push(node); } } };
  els.speakToggle.checked = true;
  const win = {
    speechSynthesis: { paused: false, resume() {}, getVoices() { return [{ name: "Daniel", lang: "en-GB" }]; }, speak(utt) { queued.push(utt); }, cancel() {} },
    SpeechSynthesisUtterance: function (utter) { this.text = utter; },
    SpeechRecognition: SpeechRec,
  };
  const ctx = {
    window: win, Sim, JSON, Promise, Error,
    document: { getElementById(id) { return els[id] || null; }, createElement() { return { className: "", textContent: "" }; } },
    start(id, custom) {
      starts.push([id, custom]);
      ctx.run = Sim.buildRun(id, custom || "", { apple:true, llama:true, llamacpp:true, mcp:true, openrouter:true, vector:true });
    },
    fetch(url, opts) { calls.push({ url, opts }); return fetchImpl(url, opts); },
    live: false, env: "dev",
  };
  win.window = win;
  const src = [
    text.slice(bootAt, paintAt + "paintVoice();".length),
    extract(text, "function spokenAnswer(prompt, scenarioId)"),
    extract(text, "function maybeSpeak(prompt, scenarioId, force)"),
    extract(text, "function askComponent(scenarioId)"),
    extract(text, "function askDev(prompt, forceSpeak, scenarioId)"),
    extract(text, "function runScenario(key)"),
    extract(text, "function runCustom()"),
    text.slice(listenAt, listenEnd + bind.length),
    "this.runTheCustom=function(){ runCustom(); };",
    "this.runTheScenario=function(key){ runScenario(key); };",
  ].join("\n");
  vm.createContext(ctx);
  vm.runInContext(src, ctx, { filename: name });
  const fail = [];
  function check(label, cond) { if (!cond) fail.push(name + " " + label); }
  els.customInput.value = "rent notice";
  ctx.runTheCustom();
  check("sim-run", calls.length === 0 && starts.length === 1 && queued.length === 1 && queued[0].text === "Processed locally by Jarvis: rent notice");
  calls.length = 0; queued.length = 0; starts.length = 0;
  els.listenBtn.listeners.click();
  let mic = recs[recs.length - 1];
  mic.onresult({ resultIndex: 0, results: [[{ transcript: "how many animals" }]] });
  mic.onend();
  check("sim-listen", calls.length === 0 && queued.length === 1 && queued[0].text.indexOf("12 animals") >= 0);
  ctx.live = true; ctx.env = "dev";
  calls.length = 0; queued.length = 0; starts.length = 0; els.traceLog.children.length = 0;
  els.speakToggle.checked = true;
  els.customInput.value = "how many animals";
  fetchImpl = () => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ content: "North pasture is clear.", selectedModelId: "qwen3.5:9b" }) });
  ctx.runTheCustom();
  const started = starts.length === 1 && calls.length === 1;
  await drain();
  const body = calls[0] ? JSON.parse(calls[0].opts.body) : {};
  const trace = els.traceLog.children.map((node) => node.textContent).join(" ");
  check("live-run", started && calls[0].url === "/api/ask" && calls[0].opts.method === "POST" && body.component === "ranchbrain" && body.prompt === "how many animals" && queued.length === 1 && queued[0].text === "North pasture is clear." && trace.indexOf("qwen3.5:9b") >= 0 && els.lastPrompt.textContent === "how many animals" && els.bottomPrompt.textContent === "Last prompt · how many animals");
  calls.length = 0; queued.length = 0; starts.length = 0; els.traceLog.children.length = 0;
  els.speakToggle.checked = false;
  els.listenBtn.listeners.click();
  mic = recs[recs.length - 1];
  mic.onresult({ resultIndex: 0, results: [[{ transcript: "how many animals" }]] });
  fetchImpl = () => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ content: "Twelve head are on the north pasture.", selectedModelId: "ollama-hermes3-8b" }) });
  mic.onend();
  await drain();
  const heard = calls[0] ? JSON.parse(calls[0].opts.body) : {};
  check("live-listen", calls.length === 1 && heard.prompt === "how many animals" && queued.length === 1 && queued[0].text === "Twelve head are on the north pasture.");
  calls.length = 0; queued.length = 0;
  els.speakToggle.checked = true;
  els.customInput.value = "rent notice";
  fetchImpl = () => Promise.resolve({ ok: false, status: 403, json: () => Promise.resolve({ error: "disabled" }) });
  let threw = false;
  try { ctx.runTheCustom(); } catch (err) { threw = true; }
  await drain();
  check("run-403", !threw && queued.length === 1 && queued[0].text === "Processed locally by Jarvis: rent notice");
  calls.length = 0; queued.length = 0;
  els.listenBtn.listeners.click();
  mic = recs[recs.length - 1];
  mic.onresult({ resultIndex: 0, results: [[{ transcript: "how many animals" }]] });
  fetchImpl = () => Promise.reject(new Error("offline"));
  threw = false;
  try { mic.onend(); } catch (err) { threw = true; }
  await drain();
  check("listen-offline", !threw && queued.length === 1 && queued[0].text.indexOf("12 animals") >= 0);
  calls.length = 0; queued.length = 0; starts.length = 0;
  ctx.live = false; ctx.env = "dev";
  els.speakToggle.checked = true;
  fetchImpl = () => { throw new Error("sim"); };
  ctx.runTheScenario("lease");
  check("sim-lease", calls.length === 0 && starts.length === 1 && starts[0][0] === "lease" && queued.length === 1 && queued[0].text.indexOf("lease renewal") >= 0);
  calls.length = 0; queued.length = 0; starts.length = 0;
  ctx.live = true; ctx.env = "dev";
  fetchImpl = () => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ content: "Lease renewed on device.", selectedModelId: "ollama-hermes3-8b" }) });
  ctx.runTheScenario("lease");
  const leaseStarted = starts.length === 1 && starts[0][0] === "lease" && calls.length === 1;
  await drain();
  const leaseBody = calls[0] ? JSON.parse(calls[0].opts.body) : {};
  check("live-lease", leaseStarted && leaseBody.component === "property_manager" && queued.length === 1 && queued[0].text === "Lease renewed on device." && els.modelLine.textContent === "ollama-hermes3-8b" && els.detailGrid.children[0] && els.detailGrid.children[0].textContent === "Model · ollama-hermes3-8b");
  calls.length = 0; queued.length = 0; starts.length = 0;
  fetchImpl = () => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ content: "Twelve head are current.", selectedModelId: "qwen3.5:9b" }) });
  ctx.runTheScenario("herd");
  await drain();
  check("live-herd", calls.length === 1 && JSON.parse(calls[0].opts.body).component === "ranchbrain" && queued[0].text === "Twelve head are current.");
  calls.length = 0; queued.length = 0;
  fetchImpl = () => Promise.resolve({ ok: false, status: 403, json: () => Promise.resolve({ error: "disabled" }) });
  threw = false;
  try { ctx.runTheScenario("handbook"); } catch (err) { threw = true; }
  await drain();
  check("handbook-403", !threw && queued.length === 1 && queued[0].text.indexOf("127 vector chunks") >= 0);
  calls.length = 0; queued.length = 0;
  ctx.live = true; ctx.env = "prod";
  fetchImpl = () => { throw new Error("prod"); };
  ctx.runTheScenario("lease");
  check("prod-lease", calls.length === 0 && queued.length === 1 && queued[0].text.indexOf("lease renewal") >= 0);
  if (fail.length) { console.error(fail.join("\n")); process.exit(1); }
}
(async function () {
  const pages = process.env.ASK_PAGES.split(",");
  for (let i = 0; i < pages.length; i += 1) await prove(pages[i], fs.readFileSync(pages[i], "utf8"));
})().catch((err) => { console.error(err && err.stack ? err.stack : err); process.exit(1); });
"""
        result = subprocess.run(
            ["node", "-e", probe],
            check=False,
            capture_output=True,
            text=True,
            cwd=str(APP_DIR),
            env={
                "PATH": os.environ.get("PATH", ""),
                "ASK_PAGES": f"{APP_DIR / 'index.html'},{APP_DIR / 'index-connected.html'}",
            },
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_dev_only_voice_and_live_ask(self) -> None:
        disk = (APP_DIR / "index-dev-only.html").read_text(encoding="utf-8")
        served = self.get("/dev-only")[2].decode("utf-8")
        self.assertEqual(disk, served)
        self.assertIn('id="voiceViz" class="idle" data-state="idle"', disk)
        self.assertIn('id="voiceLabel"', disk)
        self.assertIn("z-index:1;pointer-events:none", disk)
        self.assertIn("top:40%", disk)
        self.assertIn("@media (prefers-reduced-motion: reduce)", disk)
        self.assertIn("window.JarvisVoice={setState:setVoiceState,getState:voiceShown,speak:speak,stopSpeaking:stopSpeaking}", disk)
        self.assertIn('id="listenBtn"', disk)
        self.assertIn('id="speakToggle" type="checkbox" checked', disk)
        self.assertIn('var names=["Daniel","Arthur","Oliver","Samantha"];', disk)
        self.assertIn("utt.rate=1.0;", disk)
        self.assertIn("utt.volume=1.0;", disk)
        self.assertIn('fetch("/api/ask"', disk)
        self.assertIn('return "property_manager"', disk)
        self.assertIn('return "ranchbrain"', disk)
        self.assertIn("if(hb)buildRun(hb);},300);", disk)
        self.assertIn("https://unpkg.com/three@0.160.0/build/three.min.js", disk)
        self.assertIn('src="/OrbitControls.js"', disk)
        self.assertNotIn("importmap", disk)
        self.assertNotIn("esm.sh", disk)
        self.assertNotIn("babel", disk.lower())
        self.assertNotIn("100.85.36.72", disk)
        self.assertNotIn("intelmini.local", disk)
        prod = self.get("/prod-only")[2].decode("utf-8")
        self.assertNotIn("/api/ask", prod)
        self.assertNotIn("function askDev", prod)
        probe = r"""
const fs = require("fs");
const vm = require("vm");
function extract(source, signature) {
  const at = source.indexOf(signature);
  const open = source.indexOf("{", at);
  let depth = 0;
  for (let i = open; i < source.length; i += 1) {
    if (source[i] === "{") depth += 1;
    else if (source[i] === "}") { depth -= 1; if (depth === 0) return source.slice(at, i + 1); }
  }
  return "";
}
const dev = fs.readFileSync(process.env.DEV_PAGE, "utf8");
const voiceAt = dev.indexOf("function voiceShown()");
const marker = "window.JarvisVoice={setState:setVoiceState,getState:voiceShown,speak:speak,stopSpeaking:stopSpeaking};";
const voiceSrc = dev.slice(voiceAt, dev.indexOf(marker) + marker.length);
const calls = [], queued = [], starts = [], logs = [], recs = [];
let fetchImpl = () => { throw new Error("unused"); };
function SpeechRec() {}
SpeechRec.prototype.start = function () { recs.push(this); };
SpeechRec.prototype.abort = function () {};
const els = { voiceViz: { className: "", textContent: "", setAttribute() {}, classList: { remove() {}, add() {} } }, voiceLabel: { textContent: "" }, listenBtn: { listeners: {}, setAttribute() {}, addEventListener(type, fn) { this.listeners[type] = fn; } }, speakToggle: { checked: true }, customPrompt: { value: "" } };
const win = { speechSynthesis: { paused: false, resume() {}, getVoices() { return [{ name: "Samantha", lang: "en-US" }]; }, speak(utt) { queued.push(utt); }, cancel() {} }, SpeechSynthesisUtterance: function (text) { this.text = text; this.rate = 0; this.volume = 0; }, SpeechRecognition: SpeechRec };
const ctx = { window: win, document: { getElementById(id) { return els[id] || null; } }, JSON, Promise, Error, pageMode: "SIM", voiceRec: false, voiceUtt: false, voicePinned: "idle", currentUtter: null, activeRec: null, iEls: { model: { textContent: "" }, prompt: { textContent: "" } }, buildRun(scenario) { starts.push(scenario); }, addLog(layer, msg) { logs.push(String(msg)); }, fetch(url, opts) { calls.push({ url, opts }); return fetchImpl(url, opts); } };
win.window = win;
const src = [voiceSrc, "function fixtureLine(scenario)", "function speakIf(text, force)", "function askComponentFor(id)", "function askLocked(scenario, forceSpeak)", "function routeScenario(scenario, forceSpeak)", "function beginListen()"].map((item, index) => index === 0 ? item : extract(dev, item)).concat(["document.getElementById('listenBtn').addEventListener('click', beginListen);", "this.route=function(s, force){ routeScenario(s, force); };"]).join("\n");
vm.createContext(ctx);
vm.runInContext(src, ctx, { filename: "dev-only.js" });
const fail = [];
function check(name, cond) { if (!cond) fail.push(name); }
ctx.route({ id: "lease", prompt: "Parse lease" }, false);
check("sim", calls.length === 0 && starts.length === 1 && queued[0].text === "Lease terms captured locally for Oak Grove.");
calls.length = 0; queued.length = 0; starts.length = 0; logs.length = 0;
ctx.pageMode = "LIVE";
fetchImpl = () => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ content: "Oak Grove lease is current.", selectedModelId: "ollama-hermes3-8b" }) });
ctx.route({ id: "lease", prompt: "Parse lease" }, false);
Promise.resolve().then(() => new Promise((resolve) => setImmediate(resolve))).then(() => new Promise((resolve) => setImmediate(resolve))).then(() => {
  const body = JSON.parse(calls[0].opts.body);
  check("live-lease", body.component === "property_manager" && queued[0].text === "Oak Grove lease is current." && ctx.iEls.model.textContent === "ollama-hermes3-8b" && ctx.iEls.prompt.textContent === "Parse lease");
  calls.length = 0; queued.length = 0;
  fetchImpl = () => Promise.resolve({ ok: false, status: 403, json: () => Promise.resolve({ error: "disabled" }) });
  ctx.route({ id: "herd", prompt: "Count the herd" }, false);
  return new Promise((resolve) => setImmediate(resolve));
}).then(() => new Promise((resolve) => setImmediate(resolve))).then(() => {
  check("fallback", queued.length === 1 && queued[0].text === "Herd count 12 reconciled locally.");
  if (fail.length) { console.error(fail.join("\n")); process.exit(1); }
}).catch((err) => { console.error(err && err.stack ? err.stack : err); process.exit(1); });
"""
        result = subprocess.run(
            ["node", "-e", probe],
            check=False,
            capture_output=True,
            text=True,
            env={"PATH": os.environ.get("PATH", ""), "DEV_PAGE": str(APP_DIR / "index-dev-only.html")},
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

