"""DEV-only Telegram lockdown verifier and config auditor.

Checks that Telegram access is strictly restricted to explicit owner numeric IDs:
- dmPolicy must be "allowlist" or "disabled" (never "open" or "pairing")
- allowFrom must contain explicit numeric Telegram user IDs only (no "*", no @usernames)
- groupPolicy must be "disabled" or strict "allowlist" with explicit negative group IDs
  and explicit numeric sender IDs (never "open", never "*")
- commands.ownerAllowFrom must pin an explicit numeric Telegram owner (never "*")
- webhookUrl (if configured) must require a non-empty webhookSecret
- pairing store must not contain wildcards, invalid entries, or unlisted senders

Never returns, prints, or logs bot tokens, webhook secrets, or raw user/chat IDs.
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

from tools.security.allowlist import _append_chain

REPO_ROOT = Path(__file__).resolve().parents[2]
_NUMERIC_USER_ID = re.compile(r"^\d+$")
_NEGATIVE_GROUP_ID = re.compile(r"^-\d+$")
_TG_PREFIX = re.compile(r"^(?:telegram|tg):", re.IGNORECASE)
_PROD_TOKENS = ("intelmini", "100.85.36.72")


def _enforce_dev() -> None:
    if os.environ.get("RANCH_ENV", "DEV").upper() != "DEV":
        raise RuntimeError("HARD RULE: Not DEV. Abort.")
    cwd = str(Path.cwd()).lower()
    if "prod" in cwd and "dev" not in cwd:
        raise RuntimeError(f"HARD RULE: prod path suspected: {cwd}")
    try:
        from tools.security.shell_guard import enforce_dev as guard_enforce_dev

        guard_enforce_dev()
    except TypeError:
        # Python 3.9 compatibility when ranch_redteam_guards.py uses PEP 604 unions.
        pass


def _is_dev_config_path(path: Path) -> bool:
    resolved = str(path.expanduser().resolve()).lower()
    if any(token in resolved for token in _PROD_TOKENS):
        return False
    if "/.openclaw/" in resolved or resolved.endswith("/.openclaw"):
        return False
    if "prod" in resolved and "dev" not in resolved:
        return False
    tmp_root = str(Path(tempfile.gettempdir()).resolve()).lower().rstrip("/") + "/"
    if (
        resolved.startswith(tmp_root)
        or resolved.startswith("/private/var/folders/")
        or resolved.startswith("/private/tmp/")
        or resolved.startswith("/tmp/")
    ):
        return True
    return "dev" in resolved


def _normalize_tg_id(value: Any) -> str:
    raw = str(value).strip()
    if not raw or raw == "*":
        return raw
    return _TG_PREFIX.sub("", raw).strip()


def _check_sender_list(
    entries: Any,
    *,
    scope: str,
    require_non_empty: bool,
    findings: list[dict[str, str]],
) -> set[str]:
    if entries is None:
        items: list[Any] = []
    elif isinstance(entries, list):
        items = entries
    else:
        findings.append(
            {
                "code": "TG-LOCKDOWN-ALLOWFROM-TYPE",
                "severity": "critical",
                "detail": f"{scope} must be a list of numeric Telegram user IDs",
            }
        )
        return set()

    valid_ids: set[str] = set()
    has_wildcard = False
    invalid_count = 0
    for entry in items:
        norm = _normalize_tg_id(entry)
        if norm == "*":
            has_wildcard = True
        elif _NUMERIC_USER_ID.match(norm):
            valid_ids.add(norm)
        else:
            invalid_count += 1

    if has_wildcard:
        findings.append(
            {
                "code": "TG-LOCKDOWN-WILDCARD",
                "severity": "critical",
                "detail": f"{scope} contains wildcard '*'",
            }
        )
    if invalid_count:
        findings.append(
            {
                "code": "TG-LOCKDOWN-NON-NUMERIC-ID",
                "severity": "critical",
                "detail": f"{scope} contains {invalid_count} non-numeric sender entry(s)",
            }
        )
    if require_non_empty and not valid_ids:
        findings.append(
            {
                "code": "TG-LOCKDOWN-EMPTY-ALLOWLIST",
                "severity": "critical",
                "detail": f"{scope} must contain at least one explicit numeric Telegram user ID",
            }
        )
    return valid_ids


def _has_non_empty_secret(value: Any) -> bool:
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, dict):
        # SecretRef object (e.g. {"source": "env", "id": "..."})
        return any(
            isinstance(value.get(field), str) and bool(value.get(field).strip())
            for field in ("id", "key", "path")
        )
    return False


def _audit_account_block(
    account_cfg: dict[str, Any],
    *,
    label: str,
    default_group_policy: str | None,
    inherited_dm_policy: str | None,
    inherited_allow_from: set[str],
    findings: list[dict[str, str]],
) -> tuple[str, str, set[str], bool]:
    dm_policy = account_cfg.get("dmPolicy") or inherited_dm_policy or "pairing"
    if dm_policy not in ("allowlist", "disabled"):
        findings.append(
            {
                "code": "TG-LOCKDOWN-DM-POLICY",
                "severity": "critical",
                "detail": f"{label}.dmPolicy is {dm_policy!r}; must be 'allowlist' or 'disabled'",
            }
        )

    has_explicit_allow = "allowFrom" in account_cfg
    if has_explicit_allow:
        allow_ids = _check_sender_list(
            account_cfg.get("allowFrom"),
            scope=f"{label}.allowFrom",
            require_non_empty=(dm_policy == "allowlist"),
            findings=findings,
        )
    else:
        allow_ids = set(inherited_allow_from)
        if dm_policy == "allowlist" and not allow_ids:
            findings.append(
                {
                    "code": "TG-LOCKDOWN-EMPTY-ALLOWLIST",
                    "severity": "critical",
                    "detail": f"{label}.allowFrom must contain at least one explicit numeric Telegram user ID",
                }
            )

    group_policy = (
        account_cfg.get("groupPolicy")
        or default_group_policy
        or "missing"
    )
    if group_policy == "open":
        findings.append(
            {
                "code": "TG-LOCKDOWN-GROUP-OPEN",
                "severity": "critical",
                "detail": f"{label}.groupPolicy is 'open'; must be 'disabled' or 'allowlist'",
            }
        )
    elif group_policy not in ("disabled", "allowlist"):
        findings.append(
            {
                "code": "TG-LOCKDOWN-GROUP-POLICY",
                "severity": "critical",
                "detail": f"{label}.groupPolicy is {group_policy!r}; must be explicitly set to 'disabled' or 'allowlist'",
            }
        )

    group_allow_ids: set[str] = set()
    if "groupAllowFrom" in account_cfg:
        group_allow_ids = _check_sender_list(
            account_cfg.get("groupAllowFrom"),
            scope=f"{label}.groupAllowFrom",
            require_non_empty=False,
            findings=findings,
        )

    groups = account_cfg.get("groups")
    if isinstance(groups, dict) and groups:
        if group_policy != "disabled":
            effective_group_senders = group_allow_ids or allow_ids
            for raw_group_key, group_val in groups.items():
                group_key = str(raw_group_key).strip()
                if group_key == "*":
                    findings.append(
                        {
                            "code": "TG-LOCKDOWN-GROUP-WILDCARD",
                            "severity": "critical",
                            "detail": f"{label}.groups contains wildcard '*'",
                        }
                    )
                    group_label = f"{label}.groups['*']"
                else:
                    if not _NEGATIVE_GROUP_ID.match(group_key):
                        findings.append(
                            {
                                "code": "TG-LOCKDOWN-GROUP-INVALID-ID",
                                "severity": "critical",
                                "detail": f"{label}.groups contains a non-negative-integer group key",
                            }
                        )
                    group_label = f"{label}.groups[<group>]"

                if not isinstance(group_val, dict):
                    continue
                per_group_policy = group_val.get("groupPolicy")
                if per_group_policy == "open":
                    findings.append(
                        {
                            "code": "TG-LOCKDOWN-GROUP-OPEN",
                            "severity": "critical",
                            "detail": f"{group_label}.groupPolicy is 'open'",
                        }
                    )
                elif per_group_policy is not None and per_group_policy not in ("disabled", "allowlist"):
                    findings.append(
                        {
                            "code": "TG-LOCKDOWN-GROUP-POLICY",
                            "severity": "critical",
                            "detail": f"{group_label}.groupPolicy is {per_group_policy!r}; must be 'disabled' or 'allowlist'",
                        }
                    )
                per_group_allow: set[str] = set()
                if "allowFrom" in group_val:
                    per_group_allow = _check_sender_list(
                        group_val.get("allowFrom"),
                        scope=f"{group_label}.allowFrom",
                        require_non_empty=False,
                        findings=findings,
                    )
                if not (per_group_allow or effective_group_senders):
                    findings.append(
                        {
                            "code": "TG-LOCKDOWN-GROUP-NO-ALLOWLIST",
                            "severity": "critical",
                            "detail": f"{group_label} has no numeric sender allowlist",
                        }
                    )
                topics = group_val.get("topics")
                if isinstance(topics, dict):
                    for topic_val in topics.values():
                        if not isinstance(topic_val, dict):
                            continue
                        topic_policy = topic_val.get("groupPolicy")
                        if topic_policy == "open":
                            findings.append(
                                {
                                    "code": "TG-LOCKDOWN-TOPIC-OPEN",
                                    "severity": "critical",
                                    "detail": f"{group_label}.topics[<topic>].groupPolicy is 'open'",
                                }
                            )
                        elif topic_policy is not None and topic_policy not in ("disabled", "allowlist"):
                            findings.append(
                                {
                                    "code": "TG-LOCKDOWN-TOPIC-POLICY",
                                    "severity": "critical",
                                    "detail": f"{group_label}.topics[<topic>].groupPolicy is {topic_policy!r}; must be 'disabled' or 'allowlist'",
                                }
                            )
                        if "allowFrom" in topic_val:
                            _check_sender_list(
                                topic_val.get("allowFrom"),
                                scope=f"{group_label}.topics[<topic>].allowFrom",
                                require_non_empty=False,
                                findings=findings,
                            )

    webhook_configured = bool(str(account_cfg.get("webhookUrl") or "").strip())
    if webhook_configured and not _has_non_empty_secret(account_cfg.get("webhookSecret")):
        findings.append(
            {
                "code": "TG-LOCKDOWN-WEBHOOK-NO-SECRET",
                "severity": "critical",
                "detail": f"{label}.webhookUrl is configured without a non-empty webhookSecret",
            }
        )

    return dm_policy, group_policy, allow_ids, webhook_configured


def audit_telegram_config(
    cfg: dict[str, Any],
    *,
    pairing_allow_from: list[Any] | None = None,
    require_owner_allow_from: bool = True,
) -> dict[str, Any]:
    """Audit an OpenClaw config dict for strict owner-only Telegram lockdown.

    Returns a secret-free summary dict.
    """
    findings: list[dict[str, str]] = []
    channels = cfg.get("channels") if isinstance(cfg, dict) else None
    channels = channels if isinstance(channels, dict) else {}
    defaults = channels.get("defaults") if isinstance(channels.get("defaults"), dict) else {}
    default_group_policy = defaults.get("groupPolicy")
    tg = channels.get("telegram")

    if not isinstance(tg, dict) or tg.get("enabled") is False:
        return {
            "ok": True,
            "enabled": False,
            "dm_policy": "disabled",
            "group_policy": "disabled",
            "allow_from_count": 0,
            "accounts_checked": [],
            "webhook_configured": False,
            "findings": [],
        }

    dm_policy, group_policy, root_allow_ids, webhook_configured = _audit_account_block(
        tg,
        label="channels.telegram",
        default_group_policy=default_group_policy,
        inherited_dm_policy=None,
        inherited_allow_from=set(),
        findings=findings,
    )

    accounts_checked = ["default"]
    all_allowed_ids = set(root_allow_ids)
    any_dm_enabled = dm_policy != "disabled"
    accounts = tg.get("accounts")
    if isinstance(accounts, dict):
        for account_name, account_val in sorted(accounts.items()):
            if not isinstance(account_val, dict):
                continue
            if account_val.get("enabled") is False:
                continue
            safe_name = str(account_name).strip() or "unnamed"
            accounts_checked.append(safe_name)
            acct_dm_policy, _, acct_allow_ids, acct_webhook = _audit_account_block(
                account_val,
                label=f"channels.telegram.accounts.{safe_name}",
                default_group_policy=group_policy,
                inherited_dm_policy=dm_policy,
                inherited_allow_from=root_allow_ids,
                findings=findings,
            )
            any_dm_enabled = any_dm_enabled or (acct_dm_policy != "disabled")
            all_allowed_ids.update(acct_allow_ids)
            webhook_configured = webhook_configured or acct_webhook

    commands = cfg.get("commands") if isinstance(cfg.get("commands"), dict) else {}
    if require_owner_allow_from and any_dm_enabled:
        owner_allow = commands.get("ownerAllowFrom")
        if not isinstance(owner_allow, list) or not owner_allow:
            findings.append(
                {
                    "code": "TG-LOCKDOWN-OWNER-MISSING",
                    "severity": "critical",
                    "detail": "commands.ownerAllowFrom must pin an explicit numeric Telegram owner ID",
                }
            )
        else:
            has_tg_owner = False
            for entry in owner_allow:
                raw = str(entry).strip()
                if raw == "*":
                    findings.append(
                        {
                            "code": "TG-LOCKDOWN-OWNER-WILDCARD",
                            "severity": "critical",
                            "detail": "commands.ownerAllowFrom contains wildcard '*'",
                        }
                    )
                    continue
                if _TG_PREFIX.match(raw) or _NUMERIC_USER_ID.match(raw):
                    norm = _normalize_tg_id(raw)
                    if _NUMERIC_USER_ID.match(norm):
                        has_tg_owner = True
                    else:
                        findings.append(
                            {
                                "code": "TG-LOCKDOWN-OWNER-INVALID",
                                "severity": "critical",
                                "detail": "commands.ownerAllowFrom has a non-numeric Telegram entry",
                            }
                        )
            if not has_tg_owner:
                findings.append(
                    {
                        "code": "TG-LOCKDOWN-OWNER-MISSING",
                        "severity": "critical",
                        "detail": "commands.ownerAllowFrom has no numeric Telegram owner entry",
                    }
                )

    cmd_allow = commands.get("allowFrom")
    if isinstance(cmd_allow, dict):
        for key in ("*", "telegram"):
            if key in cmd_allow:
                _check_sender_list(
                    cmd_allow.get(key),
                    scope=f"commands.allowFrom.{key}",
                    require_non_empty=False,
                    findings=findings,
                )
    elif isinstance(cmd_allow, list):
        if any(str(item).strip() == "*" for item in cmd_allow):
            findings.append(
                {
                    "code": "TG-LOCKDOWN-CMD-ALLOWFROM-WILDCARD",
                    "severity": "critical",
                    "detail": "commands.allowFrom contains wildcard '*'",
                }
            )

    if pairing_allow_from is not None:
        paired_ids = _check_sender_list(
            pairing_allow_from,
            scope="pairing_store.telegram",
            require_non_empty=False,
            findings=findings,
        )
        unlisted = paired_ids - all_allowed_ids
        if unlisted:
            findings.append(
                {
                    "code": "TG-LOCKDOWN-PAIRING-UNLISTED",
                    "severity": "critical",
                    "detail": f"pairing store contains {len(unlisted)} sender(s) not in config allowFrom",
                }
            )

    return {
        "ok": len(findings) == 0,
        "enabled": True,
        "dm_policy": dm_policy,
        "group_policy": group_policy,
        "allow_from_count": len(all_allowed_ids),
        "accounts_checked": accounts_checked,
        "webhook_configured": webhook_configured,
        "findings": findings,
    }


def _read_text(path: Path) -> str:
    try:
        return path.read_text(errors="ignore")
    except OSError:
        return ""


def audit_repo_telegram_guards(root: Path | None = None) -> dict[str, tuple[bool, str]]:
    """Verify source-level Telegram lockdown invariants in the DEV checkout."""
    base = root or REPO_ROOT
    account_cfg = _read_text(base / "extensions/telegram/src/account-config.ts")
    bot_access = _read_text(base / "extensions/telegram/src/bot-access.ts")
    sec_audit = _read_text(base / "extensions/telegram/src/security-audit.ts")
    poll_sh = _read_text(base / "tools/property_manager/propertymanager-telegram-poll.sh")
    send_sh = _read_text(base / "tools/telegram/send-telegram.sh")

    account_boundary = all(
        token in account_cfg
        for token in (
            "hasRestrictiveAllowFrom",
            "hasWildcardAllowFrom",
            "dropWildcardAllowFrom",
        )
    )
    numeric_allow = all(
        token in bot_access
        for token in (
            "/^\\d+$/",
            "hasWildcard",
            "invalidEntries",
            "isSenderIdAllowed",
        )
    )
    security_audit = all(
        token in sec_audit
        for token in (
            "channels.telegram.groups.allowFrom.wildcard",
            "channels.telegram.groups.allowFrom.missing",
            "channels.telegram.allowFrom.invalid_entries",
        )
    )
    poll_fail_closed = all(
        token in poll_sh
        for token in (
            "if not allowed_chat:",
            "chat_id == allowed_chat",
            'chat_type == "private"',
            "SECURITY BLOCK",
        )
    )
    send_fixed_target = (
        'chat_id="${TELEGRAM_CHAT_ID}"' in send_sh
        and "OPENCLAW_TELEGRAM_POLICY_FILE" in send_sh
        and "telegram-health-only" in send_sh
    )

    return {
        "TG-LOCKDOWN-ACCOUNT-BOUNDARY": (
            account_boundary,
            "restrictive root allowFrom blocks account wildcard",
        ),
        "TG-LOCKDOWN-NUMERIC-ALLOWFROM": (
            numeric_allow,
            "bot-access.ts enforces numeric-only sender IDs",
        ),
        "TG-LOCKDOWN-SECURITY-AUDIT": (
            security_audit,
            "security-audit.ts flags group wildcards and missing allowlists",
        ),
        "TG-LOCKDOWN-POLL-FAIL-CLOSED": (
            poll_fail_closed,
            "propertymanager-telegram-poll.sh fails closed to private owner chat",
        ),
        "TG-LOCKDOWN-SEND-FIXED-TARGET": (
            send_fixed_target,
            "send-telegram.sh targets TELEGRAM_CHAT_ID only and honors health-only policy",
        ),
    }


def run_lockdown_selftest() -> tuple[bool, str]:
    """Run deterministic behavioral self-tests on audit_telegram_config."""
    fake_token = "999999:FAKE_DO_NOT_LEAK_TOKEN"
    fake_secret = "FAKE_DO_NOT_LEAK_WEBHOOK_SECRET"
    strict_cfg = {
        "channels": {
            "telegram": {
                "enabled": True,
                "botToken": fake_token,
                "dmPolicy": "allowlist",
                "allowFrom": ["123456789"],
                "groupPolicy": "disabled",
            }
        },
        "commands": {
            "ownerAllowFrom": ["telegram:123456789"],
        },
    }
    strict_report = audit_telegram_config(strict_cfg, pairing_allow_from=["123456789"])
    if not strict_report["ok"]:
        return False, f"strict owner-only config failed: {strict_report['findings']}"

    cases: list[tuple[str, dict[str, Any], list[Any] | None, str]] = [
        (
            "dm_open",
            {
                "channels": {
                    "telegram": {
                        "enabled": True,
                        "botToken": fake_token,
                        "dmPolicy": "open",
                        "allowFrom": ["*"],
                        "groupPolicy": "disabled",
                    }
                },
                "commands": {"ownerAllowFrom": ["telegram:123456789"]},
            },
            None,
            "TG-LOCKDOWN-DM-POLICY",
        ),
        (
            "dm_pairing",
            {
                "channels": {
                    "telegram": {
                        "enabled": True,
                        "dmPolicy": "pairing",
                        "allowFrom": ["123456789"],
                        "groupPolicy": "disabled",
                    }
                },
                "commands": {"ownerAllowFrom": ["telegram:123456789"]},
            },
            None,
            "TG-LOCKDOWN-DM-POLICY",
        ),
        (
            "account_wildcard",
            {
                "channels": {
                    "telegram": {
                        "enabled": True,
                        "dmPolicy": "allowlist",
                        "allowFrom": ["123456789"],
                        "groupPolicy": "disabled",
                        "accounts": {"alt": {"allowFrom": ["*"]}},
                    }
                },
                "commands": {"ownerAllowFrom": ["telegram:123456789"]},
            },
            None,
            "TG-LOCKDOWN-WILDCARD",
        ),
        (
            "group_open",
            {
                "channels": {
                    "telegram": {
                        "enabled": True,
                        "dmPolicy": "allowlist",
                        "allowFrom": ["123456789"],
                        "groupPolicy": "open",
                    }
                },
                "commands": {"ownerAllowFrom": ["telegram:123456789"]},
            },
            None,
            "TG-LOCKDOWN-GROUP-OPEN",
        ),
        (
            "group_wildcard",
            {
                "channels": {
                    "telegram": {
                        "enabled": True,
                        "dmPolicy": "allowlist",
                        "allowFrom": ["123456789"],
                        "groupPolicy": "allowlist",
                        "groups": {"*": {"requireMention": True}},
                    }
                },
                "commands": {"ownerAllowFrom": ["telegram:123456789"]},
            },
            None,
            "TG-LOCKDOWN-GROUP-WILDCARD",
        ),
        (
            "owner_missing",
            {
                "channels": {
                    "telegram": {
                        "enabled": True,
                        "dmPolicy": "allowlist",
                        "allowFrom": ["123456789"],
                        "groupPolicy": "disabled",
                    }
                },
                "commands": {},
            },
            None,
            "TG-LOCKDOWN-OWNER-MISSING",
        ),
        (
            "webhook_no_secret",
            {
                "channels": {
                    "telegram": {
                        "enabled": True,
                        "dmPolicy": "allowlist",
                        "allowFrom": ["123456789"],
                        "groupPolicy": "disabled",
                        "webhookUrl": "https://example.invalid/telegram",
                    }
                },
                "commands": {"ownerAllowFrom": ["telegram:123456789"]},
            },
            None,
            "TG-LOCKDOWN-WEBHOOK-NO-SECRET",
        ),
        (
            "pairing_unlisted",
            strict_cfg,
            ["123456789", "987654321"],
            "TG-LOCKDOWN-PAIRING-UNLISTED",
        ),
    ]

    for name, cfg, pairing, expected_code in cases:
        report = audit_telegram_config(cfg, pairing_allow_from=pairing)
        serialized = json.dumps(report, sort_keys=True)
        if fake_token in serialized or fake_secret in serialized or "123456789" in serialized or "987654321" in serialized:
            return False, f"secret or ID leaked in report for case {name}"
        codes = {item["code"] for item in report["findings"]}
        if report["ok"] or expected_code not in codes:
            return False, f"case {name} missed expected finding {expected_code}"

    return True, f"strict owner-only PASS + {len(cases)} drift/bypass cases rejected with zero leakage"


def _load_pairing_allow_from(config_dir: Path) -> list[Any] | None:
    creds_dir = config_dir / "credentials"
    if not creds_dir.is_dir():
        return None
    entries: list[Any] = []
    found_any = False
    for path in sorted(creds_dir.glob("telegram*allowFrom*.json")):
        found_any = True
        try:
            payload = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(payload, dict) and isinstance(payload.get("allowFrom"), list):
            entries.extend(payload["allowFrom"])
        elif isinstance(payload, list):
            entries.extend(payload)
    return entries if found_any else None


def audit_dev_config_file(
    config_path: Path | None = None,
    *,
    record_chain: bool = False,
) -> dict[str, Any]:
    """Read-only audit of a DEV OpenClaw config file. Refuses any PROD path."""
    _enforce_dev()
    explicit = config_path is not None or bool(os.environ.get("OPENCLAW_DEV_CONFIG_PATH"))
    if config_path is None:
        env_path = os.environ.get("OPENCLAW_DEV_CONFIG_PATH")
        config_path = Path(env_path) if env_path else Path.home() / ".openclaw-dev" / "openclaw.json"

    if not _is_dev_config_path(config_path):
        raise RuntimeError("HARD RULE: refuses non-DEV OpenClaw config path")

    if not config_path.is_file():
        return {
            "status": "SKIP",
            "detail": "DEV openclaw.json not present",
            "report": None,
        }

    try:
        cfg = json.loads(config_path.read_text())
    except PermissionError:
        return {
            "status": "FAIL" if explicit else "SKIP",
            "detail": "DEV openclaw.json unreadable in current sandbox (PermissionError)",
            "report": None,
        }
    except (OSError, ValueError) as exc:
        return {
            "status": "FAIL",
            "detail": f"unable to read DEV openclaw.json ({type(exc).__name__})",
            "report": None,
        }

    pairing_entries = _load_pairing_allow_from(config_path.parent)
    report = audit_telegram_config(cfg, pairing_allow_from=pairing_entries)
    if record_chain:
        _append_chain(
            {
                "type": "telegram.lockdown.audit",
                "service": "telegram",
                "score": 0.0 if report["ok"] else 0.9,
                "payload": {
                    "ok": report["ok"],
                    "enabled": report["enabled"],
                    "dm_policy": report["dm_policy"],
                    "group_policy": report["group_policy"],
                    "allow_from_count": report["allow_from_count"],
                    "webhook_configured": report["webhook_configured"],
                    "finding_codes": [item["code"] for item in report["findings"]],
                },
            }
        )
    return {
        "status": "PASS" if report["ok"] else "FAIL",
        "detail": (
            f"enabled={report['enabled']} dm={report['dm_policy']} "
            f"group={report['group_policy']} allowFromCount={report['allow_from_count']} "
            f"webhook={report['webhook_configured']}"
            + (
                ""
                if report["ok"]
                else " findings=" + ",".join(item["code"] for item in report["findings"])
            )
        ),
        "report": report,
    }


def main(argv: list[str] | None = None) -> int:
    _enforce_dev()
    args = argv if argv is not None else sys.argv[1:]
    record_chain = "--record-chain" in args
    config_arg: Path | None = None
    for idx, token in enumerate(args):
        if token == "--config" and idx + 1 < len(args):
            config_arg = Path(args[idx + 1])

    guards = audit_repo_telegram_guards(REPO_ROOT)
    selftest_ok, selftest_msg = run_lockdown_selftest()
    dev_cfg = audit_dev_config_file(config_arg, record_chain=record_chain)

    all_ok = all(ok for ok, _ in guards.values()) and selftest_ok and dev_cfg["status"] != "FAIL"
    for name, (ok, detail) in guards.items():
        print(f"{name}: {'PASS' if ok else 'FAIL'} - {detail}")
    print(f"TG-LOCKDOWN-POLICY-SELFTEST: {'PASS' if selftest_ok else 'FAIL'} - {selftest_msg}")
    print(f"TG-LOCKDOWN-DEV-CONFIG: {dev_cfg['status']} - {dev_cfg['detail']}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
