"""Fail-closed Redis quarantine and memory-freeze tests for tools/chat_agent/chat_agent.py."""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import redis

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.chat_agent import chat_agent

_ENV_KEYS = (
    "RANCH_SENTINEL_ENABLED",
    "RANCH_DETECTOR_ENABLED",
    "OPENCLAW_REDIS_HOST",
)


class _StubRedis:
    def __init__(self, values: dict[str, object] | None = None, exc: Exception | None = None):
        self.values = values or {}
        self.exc = exc
        self.get_calls: list[str] = []
        self.lpush_calls: list[tuple[str, str]] = []

    def get(self, key: str):
        self.get_calls.append(key)
        if self.exc is not None:
            raise self.exc
        return self.values.get(key)

    def lrange(self, _key: str, _start: int, _end: int):
        if self.exc is not None:
            raise self.exc
        return []

    def lpush(self, key: str, payload: str):
        if self.exc is not None:
            raise self.exc
        self.lpush_calls.append((key, payload))
        return 1


class ChatAgentRedisFailClosedTests(unittest.TestCase):
    def setUp(self):
        self._saved_env = {key: os.environ.get(key) for key in _ENV_KEYS}
        os.environ["RANCH_SENTINEL_ENABLED"] = "1"

    def tearDown(self):
        for key, value in self._saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def test_quarantine_disabled_stays_open_without_touching_redis(self):
        os.environ["RANCH_SENTINEL_ENABLED"] = "0"
        stub = _StubRedis(exc=redis.ConnectionError("redis down"))
        with patch.object(chat_agent, "r", stub):
            self.assertFalse(chat_agent._service_quarantined("chat_agent"))
        self.assertEqual(stub.get_calls, [])

    def test_quarantine_healthy_redis_respects_flag_values(self):
        clear = _StubRedis(values={})
        with patch.object(chat_agent, "r", clear):
            self.assertFalse(chat_agent._service_quarantined("chat_agent"))

        zero = _StubRedis(values={"openclaw:security:quarantined:chat_agent": "0"})
        with patch.object(chat_agent, "r", zero):
            self.assertFalse(chat_agent._service_quarantined("chat_agent"))

        zero_bytes = _StubRedis(values={"openclaw:security:quarantined:chat_agent": b"0"})
        with patch.object(chat_agent, "r", zero_bytes):
            self.assertFalse(chat_agent._service_quarantined("chat_agent"))

        flagged_str = _StubRedis(values={"openclaw:security:quarantined:chat_agent": "1"})
        with patch.object(chat_agent, "r", flagged_str):
            self.assertTrue(chat_agent._service_quarantined("chat_agent"))

        flagged_bytes = _StubRedis(values={"openclaw:security:quarantined:chat_agent": b"1"})
        with patch.object(chat_agent, "r", flagged_bytes):
            self.assertTrue(chat_agent._service_quarantined("chat_agent"))

    def test_unexpected_or_corrupt_redis_values_fail_closed_without_leaking_value(self):
        corrupt_values = ("", "true", "false", "corrupt-secret-val", b"true", b"\xff", 0, 1, {})
        for bad_value in corrupt_values:
            q_stderr = io.StringIO()
            q_stub = _StubRedis(values={"openclaw:security:quarantined:chat_agent": bad_value})
            with patch.object(chat_agent, "r", q_stub), contextlib.redirect_stderr(q_stderr):
                self.assertTrue(chat_agent._service_quarantined("chat_agent"))
            self.assertIn("unexpected value", q_stderr.getvalue())
            self.assertNotIn("corrupt-secret-val", q_stderr.getvalue())

            f_stderr = io.StringIO()
            f_stub = _StubRedis(values={"openclaw:security:freeze_memory": bad_value})
            with patch.object(chat_agent, "r", f_stub), contextlib.redirect_stderr(f_stderr):
                self.assertTrue(chat_agent._memory_frozen())
            self.assertIn("unexpected value", f_stderr.getvalue())
            self.assertNotIn("corrupt-secret-val", f_stderr.getvalue())

    def test_quarantine_fails_closed_on_redis_errors_timeouts_and_missing_client(self):
        errors = (
            redis.ConnectionError("secret-token-should-not-print"),
            redis.TimeoutError("timed out"),
            TimeoutError("socket timeout"),
            OSError("network unreachable"),
            RuntimeError("unexpected redis failure"),
        )
        for exc in errors:
            stderr = io.StringIO()
            stub = _StubRedis(exc=exc)
            with (
                patch.object(chat_agent, "r", stub),
                contextlib.redirect_stderr(stderr),
            ):
                self.assertTrue(chat_agent._service_quarantined("chat_agent"))
            self.assertIn(type(exc).__name__, stderr.getvalue())
            self.assertNotIn("secret-token-should-not-print", stderr.getvalue())

        stderr = io.StringIO()
        with (
            patch.object(chat_agent, "r", None),
            contextlib.redirect_stderr(stderr),
        ):
            self.assertTrue(chat_agent._service_quarantined("chat_agent"))
        self.assertIn("redis unavailable", stderr.getvalue())

    def test_memory_frozen_healthy_redis_respects_flag_values(self):
        with patch.object(chat_agent, "r", _StubRedis(values={})):
            self.assertFalse(chat_agent._memory_frozen())
        with patch.object(chat_agent, "r", _StubRedis(values={"openclaw:security:freeze_memory": "0"})):
            self.assertFalse(chat_agent._memory_frozen())
        with patch.object(chat_agent, "r", _StubRedis(values={"openclaw:security:freeze_memory": "1"})):
            self.assertTrue(chat_agent._memory_frozen())
        with patch.object(chat_agent, "r", _StubRedis(values={"openclaw:security:freeze_memory": b"1"})):
            self.assertTrue(chat_agent._memory_frozen())

    def test_memory_frozen_fails_closed_on_redis_errors_timeouts_and_missing_client(self):
        for exc in (
            redis.ConnectionError("connection refused"),
            redis.TimeoutError("read timed out"),
            TimeoutError("timeout"),
            OSError("broken pipe"),
            RuntimeError("bad state"),
        ):
            stderr = io.StringIO()
            with (
                patch.object(chat_agent, "r", _StubRedis(exc=exc)),
                contextlib.redirect_stderr(stderr),
            ):
                self.assertTrue(chat_agent._memory_frozen())
            self.assertIn(type(exc).__name__, stderr.getvalue())

        with patch.object(chat_agent, "r", None):
            self.assertTrue(chat_agent._memory_frozen())

    def test_ask_llm_blocks_outbound_call_when_redis_errors_under_sentinel(self):
        stub = _StubRedis(exc=redis.TimeoutError("timeout"))
        with (
            patch.object(chat_agent, "r", stub),
            patch.object(chat_agent, "detect_injection") as detect_mock,
            patch.object(chat_agent, "_post_local") as post_mock,
        ):
            with self.assertRaisesRegex(ValueError, "503 quarantined"):
                chat_agent.ask_llm("What is OpenClaw?")
        detect_mock.assert_not_called()
        post_mock.assert_not_called()

    def test_ask_llm_succeeds_when_redis_is_healthy_and_clear(self):
        stub = _StubRedis(values={})
        fake_resp = MagicMock()
        fake_resp.json.return_value = {"response": "OpenClaw is local."}
        with (
            patch.object(chat_agent, "r", stub),
            patch.object(chat_agent, "detect_injection", return_value=(0.0, "benign")),
            patch.object(chat_agent, "infrastructure_status", return_value="ok"),
            patch.object(chat_agent, "recent_memories", return_value="none"),
            patch.object(chat_agent, "_post_local", return_value=fake_resp) as post_mock,
        ):
            answer = chat_agent.ask_llm("What is OpenClaw?")
        self.assertEqual(answer, "OpenClaw is local.")
        post_mock.assert_called_once()

    def test_main_returns_503_and_skips_writes_when_redis_fails_closed(self):
        stub = _StubRedis(exc=redis.ConnectionError("refused"))
        stdout = io.StringIO()
        stderr = io.StringIO()
        with (
            patch.object(chat_agent, "r", stub),
            patch.object(chat_agent, "save_memory") as save_mock,
            patch.object(chat_agent, "publish") as publish_mock,
            patch.object(sys, "argv", ["chat_agent.py", "What is OpenClaw?"]),
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ):
            code = chat_agent.main()
        self.assertEqual(code, 503)
        self.assertIn("503 quarantined", stdout.getvalue())
        self.assertNotIn("Traceback", stdout.getvalue())
        self.assertNotIn("Traceback", stderr.getvalue())
        save_mock.assert_not_called()
        publish_mock.assert_not_called()

    def test_save_memory_fails_closed_when_sentinel_disabled_and_redis_down(self):
        os.environ["RANCH_SENTINEL_ENABLED"] = "0"
        stub = _StubRedis(exc=redis.ConnectionError("local redis down"))
        with (
            patch.object(chat_agent, "r", stub),
            patch.object(chat_agent, "embed") as embed_mock,
            patch.object(chat_agent.psycopg2, "connect") as connect_mock,
        ):
            saved = chat_agent.save_memory("What is OpenClaw?", "Local assistant.", injection_score=0.0)
        self.assertFalse(saved)
        embed_mock.assert_not_called()
        connect_mock.assert_not_called()

    def test_save_memory_blocks_when_frozen_or_redis_unavailable(self):
        for fake_redis in (
            _StubRedis(values={"openclaw:security:freeze_memory": "1"}),
            _StubRedis(values={"openclaw:security:quarantined:chat_agent": "1"}),
            _StubRedis(exc=redis.ConnectionError("down")),
            _StubRedis(exc=redis.TimeoutError("timeout")),
            None,
        ):
            with (
                patch.object(chat_agent, "r", fake_redis),
                patch.object(chat_agent, "embed") as embed_mock,
                patch.object(chat_agent.psycopg2, "connect") as connect_mock,
            ):
                saved = chat_agent.save_memory("What is OpenClaw?", "Local assistant.", injection_score=0.0)
            self.assertFalse(saved)
            embed_mock.assert_not_called()
            connect_mock.assert_not_called()

    def test_save_memory_writes_when_redis_healthy_and_unfrozen(self):
        stub = _StubRedis(values={})
        fake_conn = MagicMock()
        fake_cur = MagicMock()
        fake_conn.cursor.return_value = fake_cur
        with (
            patch.object(chat_agent, "r", stub),
            patch.object(chat_agent, "embed", return_value=[0.1, 0.2]) as embed_mock,
            patch.object(chat_agent.psycopg2, "connect", return_value=fake_conn),
        ):
            saved = chat_agent.save_memory("What is OpenClaw?", "Local assistant.", injection_score=0.0)
        self.assertTrue(saved)
        embed_mock.assert_called_once()
        fake_cur.execute.assert_called_once()
        fake_conn.commit.assert_called_once()

    def test_publish_blocks_when_quarantined_or_redis_errors_and_publishes_when_clear(self):
        for fake_redis in (
            _StubRedis(values={"openclaw:security:quarantined:chat_agent": "1"}),
            _StubRedis(exc=redis.TimeoutError("timeout")),
            None,
        ):
            with patch.object(chat_agent, "r", fake_redis):
                published = chat_agent.publish("Hello")
            self.assertFalse(published)
            if fake_redis is not None:
                self.assertEqual(fake_redis.lpush_calls, [])

        healthy = _StubRedis(values={})
        with patch.object(chat_agent, "r", healthy):
            published = chat_agent.publish("Hello")
        self.assertTrue(published)
        self.assertEqual(len(healthy.lpush_calls), 1)
        key, payload = healthy.lpush_calls[0]
        self.assertEqual(key, "openclaw:events")
        parsed = json.loads(payload)
        self.assertEqual(parsed["message"], "Hello")

    def test_local_first_urls_and_bounded_loopback_redis_client(self):
        self.assertTrue(chat_agent.OLLAMA_URL.startswith("http://127.0.0.1:11434"))
        self.assertTrue(chat_agent.EMBED_URL.startswith("http://127.0.0.1:11434"))
        with self.assertRaises(ValueError):
            chat_agent._validate_local_url("https://attacker.com/api/generate", "OLLAMA_GENERATE_URL")

        self.assertIsNotNone(chat_agent.r)
        conn_kwargs = chat_agent.r.connection_pool.connection_kwargs
        self.assertEqual(conn_kwargs.get("socket_connect_timeout"), chat_agent.REDIS_TIMEOUT_SECONDS)
        self.assertEqual(conn_kwargs.get("socket_timeout"), chat_agent.REDIS_TIMEOUT_SECONDS)

        with patch.object(chat_agent, "REDIS_HOST", "10.0.0.9"):
            self.assertIsNone(chat_agent._build_redis_client())


if __name__ == "__main__":
    unittest.main()
