"""Behavior tests for DEV Telegram owner-only lockdown verification.

Audit chain writes are redirected to a temp file, never redteam_logs/security_chain.jsonl.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.security import telegram_lockdown as tg

ROOT = Path(__file__).resolve().parents[2]
_ENV_KEYS = ("RANCH_ENV", "OPENCLAW_DEV_CONFIG_PATH")


def _strict_cfg() -> dict:
    return {
        "channels": {
            "telegram": {
                "enabled": True,
                "botToken": "111111:SUPER_SECRET_BOT_TOKEN_DO_NOT_LEAK",
                "dmPolicy": "allowlist",
                "allowFrom": ["123456789"],
                "groupPolicy": "disabled",
            }
        },
        "commands": {
            "ownerAllowFrom": ["telegram:123456789"],
        },
    }


class TelegramLockdownTests(unittest.TestCase):
    def setUp(self):
        self._saved = {key: os.environ.get(key) for key in _ENV_KEYS}
        os.environ["RANCH_ENV"] = "DEV"
        os.environ.pop("OPENCLAW_DEV_CONFIG_PATH", None)
        self._tmp = tempfile.TemporaryDirectory()
        self.chain_path = Path(self._tmp.name) / "security_chain.jsonl"
        self._chain_patch = patch("tools.security.allowlist._CHAIN_FILE", self.chain_path)
        self._chain_patch.start()
        self.addCleanup(self._chain_patch.stop)

    def tearDown(self):
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._tmp.cleanup()

    def test_strict_owner_only_config_passes_and_redacts_secrets_and_ids(self):
        cfg = _strict_cfg()
        report = tg.audit_telegram_config(cfg, pairing_allow_from=["123456789"])
        self.assertTrue(report["ok"])
        self.assertEqual(report["dm_policy"], "allowlist")
        self.assertEqual(report["group_policy"], "disabled")
        self.assertEqual(report["allow_from_count"], 1)
        serialized = json.dumps(report)
        self.assertNotIn("SUPER_SECRET_BOT_TOKEN_DO_NOT_LEAK", serialized)
        self.assertNotIn("123456789", serialized)

    def test_disabled_telegram_passes(self):
        report = tg.audit_telegram_config({"channels": {"telegram": {"enabled": False}}})
        self.assertTrue(report["ok"])
        self.assertFalse(report["enabled"])

    def test_explicit_private_group_with_numeric_ids_passes(self):
        cfg = _strict_cfg()
        cfg["channels"]["telegram"]["groupPolicy"] = "allowlist"
        cfg["channels"]["telegram"]["groupAllowFrom"] = ["telegram:123456789"]
        cfg["channels"]["telegram"]["groups"] = {
            "-1001234567890": {"requireMention": True}
        }
        report = tg.audit_telegram_config(cfg)
        self.assertTrue(report["ok"])
        self.assertNotIn("-1001234567890", json.dumps(report))

    def test_rejects_open_pairing_and_missing_dm_policy(self):
        for policy in ("open", "pairing", None):
            cfg = _strict_cfg()
            if policy is None:
                cfg["channels"]["telegram"].pop("dmPolicy", None)
            else:
                cfg["channels"]["telegram"]["dmPolicy"] = policy
            report = tg.audit_telegram_config(cfg)
            codes = {f["code"] for f in report["findings"]}
            self.assertFalse(report["ok"])
            self.assertIn("TG-LOCKDOWN-DM-POLICY", codes)

    def test_rejects_wildcards_and_non_numeric_allow_from(self):
        cfg = _strict_cfg()
        cfg["channels"]["telegram"]["allowFrom"] = ["*", "@owner_handle", "-10012345"]
        report = tg.audit_telegram_config(cfg)
        codes = {f["code"] for f in report["findings"]}
        self.assertIn("TG-LOCKDOWN-WILDCARD", codes)
        self.assertIn("TG-LOCKDOWN-NON-NUMERIC-ID", codes)
        self.assertIn("TG-LOCKDOWN-EMPTY-ALLOWLIST", codes)
        serialized = json.dumps(report)
        self.assertNotIn("@owner_handle", serialized)
        self.assertNotIn("-10012345", serialized)

    def test_rejects_account_level_wildcard_or_open_dm(self):
        cfg = _strict_cfg()
        cfg["channels"]["telegram"]["accounts"] = {
            "secondary": {"dmPolicy": "open", "allowFrom": ["*"]}
        }
        report = tg.audit_telegram_config(cfg)
        codes = {f["code"] for f in report["findings"]}
        self.assertIn("TG-LOCKDOWN-DM-POLICY", codes)
        self.assertIn("TG-LOCKDOWN-WILDCARD", codes)

    def test_rejects_open_group_wildcard_group_and_open_topic(self):
        cfg = _strict_cfg()
        cfg["channels"]["telegram"].pop("groupPolicy")
        cfg["channels"]["defaults"] = {"groupPolicy": "open"}
        report = tg.audit_telegram_config(cfg)
        self.assertIn("TG-LOCKDOWN-GROUP-OPEN", {f["code"] for f in report["findings"]})

        cfg2 = _strict_cfg()
        cfg2["channels"]["telegram"]["groupPolicy"] = "allowlist"
        cfg2["channels"]["telegram"]["groups"] = {
            "*": {"requireMention": True},
            "-100999": {"topics": {"42": {"groupPolicy": "open"}}},
        }
        report2 = tg.audit_telegram_config(cfg2)
        codes = {f["code"] for f in report2["findings"]}
        self.assertIn("TG-LOCKDOWN-GROUP-WILDCARD", codes)
        self.assertIn("TG-LOCKDOWN-TOPIC-OPEN", codes)

    def test_rejects_missing_group_policy_without_default(self):
        cfg = _strict_cfg()
        cfg["channels"]["telegram"].pop("groupPolicy")
        report = tg.audit_telegram_config(cfg)
        self.assertFalse(report["ok"])
        self.assertEqual(report["group_policy"], "missing")
        self.assertIn("TG-LOCKDOWN-GROUP-POLICY", {f["code"] for f in report["findings"]})

    def test_rejects_missing_or_wildcard_owner_allow_from(self):
        cfg = _strict_cfg()
        cfg["commands"] = {}
        report = tg.audit_telegram_config(cfg)
        self.assertIn("TG-LOCKDOWN-OWNER-MISSING", {f["code"] for f in report["findings"]})

        cfg2 = _strict_cfg()
        cfg2["commands"] = {"ownerAllowFrom": ["*"]}
        report2 = tg.audit_telegram_config(cfg2)
        self.assertIn("TG-LOCKDOWN-OWNER-WILDCARD", {f["code"] for f in report2["findings"]})

    def test_webhook_requires_non_empty_secret_and_never_leaks_it(self):
        cfg = _strict_cfg()
        cfg["channels"]["telegram"]["webhookUrl"] = "https://example.invalid/tg"
        report_missing = tg.audit_telegram_config(cfg)
        self.assertIn("TG-LOCKDOWN-WEBHOOK-NO-SECRET", {f["code"] for f in report_missing["findings"]})

        cfg["channels"]["telegram"]["webhookSecret"] = "TOP_SECRET_WEBHOOK_TOKEN"
        report_ok = tg.audit_telegram_config(cfg)
        self.assertTrue(report_ok["ok"])
        self.assertTrue(report_ok["webhook_configured"])
        self.assertNotIn("TOP_SECRET_WEBHOOK_TOKEN", json.dumps(report_ok))

    def test_rejects_unlisted_pairing_store_sender(self):
        cfg = _strict_cfg()
        report = tg.audit_telegram_config(cfg, pairing_allow_from=["123456789", "555555555"])
        self.assertFalse(report["ok"])
        self.assertIn("TG-LOCKDOWN-PAIRING-UNLISTED", {f["code"] for f in report["findings"]})
        self.assertNotIn("555555555", json.dumps(report))

    def test_dev_config_file_refuses_prod_paths_and_prod_env(self):
        for bad in (
            Path.home() / ".openclaw" / "openclaw.json",
            Path("/tmp/prod/openclaw.json"),
            Path("/tmp/intelmini-dev/openclaw.json"),
            Path("/tmp/100.85.36.72/dev/openclaw.json"),
        ):
            with self.assertRaises(RuntimeError):
                tg.audit_dev_config_file(bad)

        os.environ["RANCH_ENV"] = "PROD"
        with self.assertRaises(RuntimeError):
            tg.audit_dev_config_file(Path(self._tmp.name) / "dev-openclaw.json")

    def test_dev_config_file_audits_config_and_pairing_store_with_chain_log(self):
        dev_dir = Path(self._tmp.name) / "openclaw-dev"
        creds = dev_dir / "credentials"
        creds.mkdir(parents=True)
        cfg_file = dev_dir / "openclaw.json"
        cfg_file.write_text(json.dumps(_strict_cfg()))
        (creds / "telegram-default-allowFrom.json").write_text(
            json.dumps({"allowFrom": ["123456789"]})
        )

        res = tg.audit_dev_config_file(cfg_file, record_chain=True)
        self.assertEqual(res["status"], "PASS")
        self.assertTrue(self.chain_path.is_file())
        chain_text = self.chain_path.read_text()
        self.assertIn("telegram.lockdown.audit", chain_text)
        self.assertNotIn("SUPER_SECRET_BOT_TOKEN_DO_NOT_LEAK", chain_text)
        self.assertNotIn("123456789", chain_text)

        # Add an unauthorized paired outsider -> must FAIL
        (creds / "telegram-default-allowFrom.json").write_text(
            json.dumps({"allowFrom": ["123456789", "777777777"]})
        )
        res_bad = tg.audit_dev_config_file(cfg_file, record_chain=True)
        self.assertEqual(res_bad["status"], "FAIL")
        self.assertIn("TG-LOCKDOWN-PAIRING-UNLISTED", res_bad["detail"])
        self.assertNotIn("777777777", self.chain_path.read_text())

    def test_repo_guards_and_selftest_pass_on_dev_checkout(self):
        guards = tg.audit_repo_telegram_guards(ROOT)
        for name, (ok, detail) in guards.items():
            self.assertTrue(ok, f"{name} failed: {detail}")
        ok, detail = tg.run_lockdown_selftest()
        self.assertTrue(ok, detail)

    def test_send_telegram_script_respects_health_only_mute_without_network(self):
        policy_file = Path(self._tmp.name) / "telegram-health-only"
        policy_file.write_text("muted\n")
        env = dict(os.environ)
        env["OPENCLAW_TELEGRAM_POLICY_FILE"] = str(policy_file)
        proc = subprocess.run(
            ["bash", str(ROOT / "tools/telegram/send-telegram.sh"), "test message"],
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        self.assertEqual(proc.returncode, 0)
        self.assertIn("Legacy Telegram notification suppressed", proc.stdout)

    def test_secondary_account_dm_allowlist_still_requires_owner_allow_from(self):
        cfg = {
            "channels": {
                "telegram": {
                    "enabled": True,
                    "dmPolicy": "disabled",
                    "groupPolicy": "disabled",
                    "accounts": {
                        "ops": {
                            "dmPolicy": "allowlist",
                            "allowFrom": ["123456789"],
                        }
                    },
                }
            },
            "commands": {},
        }
        report = tg.audit_telegram_config(cfg)
        self.assertFalse(report["ok"])
        self.assertIn("TG-LOCKDOWN-OWNER-MISSING", {f["code"] for f in report["findings"]})

    def test_rejects_invalid_group_and_topic_policies_and_blank_secret_ref(self):
        cfg = _strict_cfg()
        cfg["channels"]["telegram"]["groupPolicy"] = "allowlist"
        cfg["channels"]["telegram"]["groups"] = {
            "-1001234567890": {
                "groupPolicy": "pairing",
                "topics": {"1": {"groupPolicy": "everyone"}},
            }
        }
        cfg["channels"]["telegram"]["webhookUrl"] = "https://example.invalid/tg"
        cfg["channels"]["telegram"]["webhookSecret"] = {"source": "env", "id": "   "}
        report = tg.audit_telegram_config(cfg)
        codes = {f["code"] for f in report["findings"]}
        self.assertIn("TG-LOCKDOWN-GROUP-POLICY", codes)
        self.assertIn("TG-LOCKDOWN-TOPIC-POLICY", codes)
        self.assertIn("TG-LOCKDOWN-WEBHOOK-NO-SECRET", codes)

    def test_is_dev_config_path_accepts_tmp_and_rejects_prod_and_home_openclaw(self):
        self.assertTrue(tg._is_dev_config_path(Path("/tmp/ranch-audit-test/openclaw.json")))
        self.assertFalse(tg._is_dev_config_path(Path("/tmp/prod/openclaw.json")))
        self.assertFalse(tg._is_dev_config_path(Path.home() / ".openclaw" / "openclaw.json"))


if __name__ == "__main__":
    unittest.main()
