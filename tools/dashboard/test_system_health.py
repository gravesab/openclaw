from __future__ import annotations

import unittest
from unittest import mock

from tools.dashboard.test_scorecard_approval import dashboard
from tools.property_manager.mcp_boundary import (
    MCP_DATABASE_URL_ENV,
    MCP_ENABLED_ENV,
    MCP_ENVIRONMENT_ENV,
)


class SystemHealthTests(unittest.TestCase):
    def test_gateway_uses_user_runtime_and_listener_uses_system_scope(self):
        omlx = {"connected": True, "status": "Online"}
        propertymanager_mcp = {"ready": True, "status": "Ready (on demand)"}
        llama_cpp = {"connected": True, "status": "Online"}

        def check_service_result(name, _command, scope):
            return (name, scope, "Connected", "#16a34a")

        with mock.patch.object(
            dashboard,
            "check_service",
            side_effect=check_service_result,
        ) as check_service:
            services = dashboard.build_system_health(
                omlx,
                propertymanager_mcp,
                llama_cpp,
            )

        calls = {call.args[0]: call.args[1:] for call in check_service.call_args_list}
        self.assertEqual(
            calls["OpenClaw Gateway"],
            (["systemctl", "--user", "is-active", "openclaw-gateway.service"], "User service"),
        )
        self.assertEqual(
            calls["OpenClaw Listener"],
            (["systemctl", "is-active", "openclaw-listener.service"], "System service"),
        )
        # The user-scope probe needs the user's runtime dir, set by run_command.
        with mock.patch.object(dashboard.subprocess, "check_output", return_value="active") as run:
            dashboard.run_command(calls["OpenClaw Gateway"][0])
        self.assertEqual(
            run.call_args.kwargs["env"]["XDG_RUNTIME_DIR"],
            f"/run/user/{dashboard.os.getuid()}",
        )
        self.assertFalse(run.call_args.kwargs.get("shell", False))
        self.assertIn(
            ("oMLX API", "HTTP endpoint", "Connected", "#16a34a"),
            services,
        )
        self.assertIn(
            ("llama.cpp API", "HTTP endpoint", "Connected", "#16a34a"),
            services,
        )
        self.assertIn(
            (
                "PropertyManager MCP",
                "On-demand stdio server",
                "Ready (on demand)",
                "#16a34a",
            ),
            services,
        )
        self.assertEqual(
            [service[0] for service in services],
            sorted((service[0] for service in services), key=str.casefold),
        )

    def test_omlx_offline_status_is_displayed_in_service_health(self):
        omlx = {"connected": False, "status": "Credentials not configured"}
        with mock.patch.object(dashboard, "check_service", return_value=("a", "b", "c", "d")):
            services = dashboard.build_system_health(
                omlx,
                {"ready": False, "status": "Disabled"},
                {"connected": False, "status": "Offline"},
            )

        self.assertIn(
            (
                "oMLX API",
                "HTTP endpoint",
                "Credentials not configured",
                "#b91c1c",
            ),
            services,
        )
        self.assertIn(
            (
                "llama.cpp API",
                "HTTP endpoint",
                "Offline",
                "#b91c1c",
            ),
            services,
        )

    def test_window_title_names_the_dev_dashboard_version_and_build(self):
        title = dashboard.format_dashboard_window_title(
            "DEV",
            "2026.5.16-beta.4",
            "386bfbb2d82",
        )
        self.assertEqual(
            title,
            "OpenClaw AI Dashboard DEV Version 2026.5.16-beta.4 Build 386bfbb2d82",
        )

    def test_window_title_reads_package_version_and_git_build(self):
        completed = mock.Mock(stdout="5a2190c67c0\n")
        with (
            mock.patch.object(
                dashboard.Path,
                "read_text",
                return_value='{"version": "2026.5.16-beta.4"}',
            ),
            mock.patch.object(dashboard.subprocess, "run", return_value=completed),
            mock.patch.dict(dashboard.os.environ, {}, clear=True),
        ):
            title = dashboard.dashboard_window_title()

        self.assertEqual(
            title,
            "OpenClaw AI Dashboard DEV Version 2026.5.16-beta.4 Build 5a2190c67c0",
        )

    def test_window_title_uses_unknown_when_version_and_build_are_unavailable(self):
        with (
            mock.patch.object(
                dashboard.Path,
                "read_text",
                side_effect=OSError("missing"),
            ),
            mock.patch.object(
                dashboard.subprocess,
                "run",
                side_effect=dashboard.subprocess.SubprocessError("git failed"),
            ),
            mock.patch.dict(dashboard.os.environ, {}, clear=True),
        ):
            title = dashboard.dashboard_window_title()

        self.assertEqual(
            title,
            "OpenClaw AI Dashboard DEV Version unknown Build unknown",
        )

    def test_propertymanager_mcp_status_uses_only_its_dev_configuration_contract(self):
        environment = {
            MCP_ENABLED_ENV: "1",
            MCP_ENVIRONMENT_ENV: "development",
            MCP_DATABASE_URL_ENV: "postgresql://redacted",
        }
        with mock.patch.dict(dashboard.os.environ, environment, clear=True):
            self.assertEqual(
                dashboard.get_propertymanager_mcp_status(),
                {"ready": True, "status": "Ready (on demand)"},
            )

    def test_propertymanager_mcp_status_never_returns_its_database_url(self):
        database_url = "postgresql://dashboard-must-not-render-this"
        environment = {
            MCP_ENABLED_ENV: "1",
            MCP_ENVIRONMENT_ENV: "development",
            MCP_DATABASE_URL_ENV: database_url,
        }
        with mock.patch.dict(dashboard.os.environ, environment, clear=True):
            status = dashboard.get_propertymanager_mcp_status()

        self.assertNotIn(database_url, str(status))

    def test_propertymanager_mcp_status_reports_its_disabled_gate(self):
        with mock.patch.dict(dashboard.os.environ, {}, clear=True):
            self.assertEqual(
                dashboard.get_propertymanager_mcp_status(),
                {"ready": False, "status": "Disabled"},
            )

    def test_dev_environment_probes_docker_gateway_and_omits_prod_only_services(self):
        omlx = {"connected": True, "status": "Online"}
        propertymanager_mcp = {"ready": True, "status": "Ready (on demand)"}
        llama_cpp = {"connected": True, "status": "Online"}

        def fake_run_command(cmd):
            if cmd[:2] == ["docker", "inspect"]:
                return "running healthy"
            if cmd[:2] == ["docker", "ps"]:
                return "ranch-sentinel-redis\nopenclaw-ai-postgres-dev\n"
            return "active"

        with (
            mock.patch.dict(
                dashboard.os.environ,
                {"OPENCLAW_DASHBOARD_ENVIRONMENT": "DEV"},
                clear=True,
            ),
            mock.patch.object(dashboard, "run_command", side_effect=fake_run_command) as run_cmd,
            mock.patch.object(dashboard, "_ollama_health", return_value="healthy"),
        ):
            services = dashboard.build_system_health(
                omlx,
                propertymanager_mcp,
                llama_cpp,
            )

        by_name = {name: (scope, status, color) for name, scope, status, color in services}
        self.assertEqual(by_name["OpenClaw Gateway"], ("Container", "Connected", "#16a34a"))
        self.assertEqual(by_name["Redis"], ("Container", "Connected", "#16a34a"))
        self.assertEqual(by_name["PostgreSQL"], ("Container", "Connected", "#16a34a"))
        self.assertNotIn("OpenClaw Listener", by_name)
        self.assertNotIn("Home Assistant", by_name)
        self.assertNotIn("Scrypted", by_name)
        inspect_calls = [c.args[0] for c in run_cmd.call_args_list if c.args[0][:2] == ["docker", "inspect"]]
        self.assertEqual(len(inspect_calls), 1)
        self.assertEqual(inspect_calls[0][2], dashboard.DEV_GATEWAY_CONTAINER)

        with mock.patch.object(dashboard, "run_command", return_value="exited unhealthy"):
            self.assertEqual(dashboard._dev_gateway_container_health(), "offline")

    def test_models_resolve_from_registry_aliases_and_env_override(self):
        with mock.patch.dict(dashboard.os.environ, {}, clear=True):
            resolved = dashboard.resolve_dashboard_models()
        self.assertIn("nomic-embed-text:latest", resolved)
        self.assertIn("hermes3:8b", resolved)
        self.assertIn("llama3.2:3b", resolved)
        self.assertNotIn("gemma3:12b", resolved)
        self.assertNotIn("gpt-oss:20b", resolved)
        self.assertNotIn("glm-4.7-flash:latest", resolved)

        with mock.patch.dict(
            dashboard.os.environ,
            {"OPENCLAW_DASHBOARD_MODELS": "qwen3.5:9b, llama3.2:3b, qwen3.5:9b"},
            clear=True,
        ):
            overridden = dashboard._configured_dashboard_models()
            panel = dashboard.model_status_panel_html(
                {
                    "connected": True,
                    "endpoint": "http://127.0.0.1:11434/api/tags",
                    "model_names": ["qwen3.5:9b", "llama3.2:3b"],
                }
            )
        self.assertEqual(overridden, ["qwen3.5:9b", "llama3.2:3b"])
        self.assertIn("qwen3.5:9b", panel)
        self.assertNotIn("FAILED:", panel)

        fallback = dashboard.resolve_dashboard_models(
            registry_path="/nonexistent/model_registry.json",
            env_override="",
        )
        self.assertEqual(fallback, dashboard.DEFAULT_OLLAMA_MODELS)

    def test_m4_health_panel_uses_ollama_http_ps_and_tags_fallback_without_ssh(self):
        ollama = {
            "connected": True,
            "response_ms": 12,
            "model_count": 3,
            "detected_models": "qwen3.5:9b, hermes3:8b, llama3.2:3b",
        }
        omlx = {"connected": False, "status": "Offline", "response_ms": "n/a", "model_count": 0, "detected_models": ""}
        llama_cpp = {"connected": True, "status": "Online", "response_ms": 4, "model_count": 1, "detected_models": "qwen3.5-9b"}

        with (
            mock.patch.object(dashboard, "M4_SSH_KEY", "/missing/key"),
            mock.patch.object(dashboard.Path, "is_file", return_value=False),
            mock.patch.object(
                dashboard,
                "get_ollama_running_models",
                return_value={
                    "ok": True,
                    "models": ["qwen3.5:9b"],
                    "loaded_count": 1,
                    "vram_bytes": int(6.6 * (1024**3)),
                    "size_bytes": int(6.6 * (1024**3)),
                },
            ),
        ):
            loaded_html = dashboard.m4_ai_health_panel_html(ollama, omlx, llama_cpp)
        self.assertIn("Online via HTTP API (1 loaded: qwen3.5:9b)", loaded_html)
        self.assertIn("Ollama VRAM (/api/ps): 6.6 GiB", loaded_html)
        self.assertNotIn("Status: unknown", loaded_html)
        self.assertNotIn("Used: unknown GiB", loaded_html)

        # Unified-memory / CPU-loaded model reports size > 0 with size_vram == 0.
        with (
            mock.patch.object(dashboard, "M4_SSH_KEY", "/missing/key"),
            mock.patch.object(dashboard.Path, "is_file", return_value=False),
            mock.patch.object(
                dashboard,
                "get_ollama_running_models",
                return_value={
                    "ok": True,
                    "models": ["hermes3:8b"],
                    "loaded_count": 1,
                    "vram_bytes": 0,
                    "size_bytes": int(4.7 * (1024**3)),
                },
            ),
        ):
            cpu_loaded_html = dashboard.m4_ai_health_panel_html(ollama, omlx, llama_cpp)
        self.assertIn("Online via HTTP API (1 loaded: hermes3:8b)", cpu_loaded_html)
        self.assertIn("Ollama memory (/api/ps): 4.7 GiB", cpu_loaded_html)
        self.assertNotIn("Ollama idle", cpu_loaded_html)

        with (
            mock.patch.object(dashboard, "M4_SSH_KEY", "/missing/key"),
            mock.patch.object(dashboard.Path, "is_file", return_value=False),
            mock.patch.object(
                dashboard,
                "get_ollama_running_models",
                return_value={
                    "ok": True,
                    "models": ["llama3.2:3b"],
                    "loaded_count": 1,
                    "vram_bytes": 0,
                    "size_bytes": 0,
                },
            ),
        ):
            active_unknown_size_html = dashboard.m4_ai_health_panel_html(ollama, omlx, llama_cpp)
        self.assertIn("Ollama active (/api/ps, 1 loaded)", active_unknown_size_html)
        self.assertNotIn("Ollama idle", active_unknown_size_html)

        with (
            mock.patch.object(dashboard, "M4_SSH_KEY", "/missing/key"),
            mock.patch.object(dashboard.Path, "is_file", return_value=False),
            mock.patch.object(
                dashboard,
                "get_ollama_running_models",
                return_value={"ok": True, "models": [], "loaded_count": 0, "vram_bytes": 0, "size_bytes": 0},
            ),
        ):
            idle_html = dashboard.m4_ai_health_panel_html(ollama, omlx, llama_cpp)
        self.assertIn("Online via HTTP API (idle, 0 loaded)", idle_html)
        self.assertIn("Ollama idle (/api/ps)", idle_html)

        with (
            mock.patch.object(dashboard, "M4_SSH_KEY", "/missing/key"),
            mock.patch.object(dashboard.Path, "is_file", return_value=False),
            mock.patch.object(
                dashboard,
                "get_ollama_running_models",
                return_value={"ok": False, "models": [], "loaded_count": 0, "vram_bytes": 0, "size_bytes": 0},
            ),
        ):
            tags_html = dashboard.m4_ai_health_panel_html(ollama, omlx, llama_cpp)
        self.assertIn("Online via HTTP API (3 installed via /api/tags)", tags_html)


if __name__ == "__main__":
    unittest.main()
