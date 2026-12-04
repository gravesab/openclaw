#!/usr/bin/env python3
"""Jarvis visualizer demo signal writer (DEV only).

Writes a scripted Ranch OS scenario to the layer signal file every
--interval seconds so the 3D page can be shown without live traffic.
Every record carries ``fixture: true`` and a "Demo:" note, so the page
labels it as a fixture; nothing here is a real request or measurement.
Real activity comes from the routing trace (tools/ai_intelligence) and
gateway_trace.mjs. Refuses to run against PROD.

  python3 live_writer.py            # cycle scenarios on DEV
  python3 live_writer.py --once     # write one and exit
"""

import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# Ensure repo root on path
ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.ai_intelligence.layer_signal import _atomic_write_json

SIGNAL_PATH = os.environ.get("OPENCLAW_LAYER_SIGNAL_PATH", "/tmp/layer-signal.json")

SCENARIOS = [
    {
        "label": "Handbook Ingest — Property Manager",
        "layer": "mcp",
        "model": "mcp boundary / property.handbook.ingest",
        "tool": "tasks.create",
        "chunks": 127,
        "tasks_created": 12,
        "app": "property.handbook.ingest",
        "note": "file.parse 48 pages -> vector.ingest 127 chunks nomic-embed -> tasks.create 12 tasks plugin-sdk",
        "tps": 42,
    },
    {
        "label": "Finance Categorize — Apple FM on-device",
        "layer": "mcp",
        "model": "mcp boundary / finance.categorize",
        "tool": "finance.categorize",
        "chunks": 12,
        "app": "finance.categorize",
        "note": "Apple FM on-device classifier local only -> Tractor Supply=FarmOps $482, Vet=AnimalHealth $220, Fuel=Ops $89",
        "tps": 38,
    },
    {
        "label": "Finance P&L Report",
        "layer": "mcp",
        "model": "mcp boundary / finance.report",
        "tool": "finance.report",
        "chunks": 24,
        "app": "finance.report",
        "note": "Monthly P&L generated, overages flagged",
        "tps": 41,
    },
    {
        "label": "Livestock Vet Check — Maple SA-104",
        "layer": "mcp",
        "model": "mcp boundary / livestock.health",
        "tool": "livestock.get",
        "chunks": 3,
        "app": "livestock.health",
        "note": "Maple SA-104 health check, vet scheduled, herd log updated",
        "tps": 36,
    },
    {
        "label": "Maintenance Triage — Well pump",
        "layer": "ollama",
        "model": "llama-3.1-8b-instruct",
        "note": "Well pump pressure low, tenant reports noise — local triage P1",
        "tps": 24,
    },
    {
        "label": "Lease Summary — Cloud path",
        "layer": "cloud",
        "model": "kimi-k3 / gpt-5",
        "note": "Summarize 24-page Riverview lease renewal — cloud fallback",
        "tps": 41,
    },
    {
        "label": "Apple Intelligence — intent classify",
        "layer": "apple-intelligence",
        "model": "on-device FM",
        "note": "intent classified as property.handbook.ingest / finance.categorize / livestock.health",
        "tps": 38,
    },
    {
        "label": "Llama.cpp Runtime — Metal warm",
        "layer": "llama.cpp",
        "model": "llama.cpp server",
        "note": "Metal backend warm, 8B resident, stream warm",
        "tps": 0,
    },
    {
        "label": "Vector Memory — nomic-embed",
        "layer": "vector",
        "model": "nomic-embed",
        "note": "127 chunks indexed cited 3 — qdrant herd + handbook",
        "tps": 0,
    },
    {
        "label": "Property Manager App — answer delivered",
        "layer": "app",
        "model": "jarvis-web",
        "note": "Property Manager — handbook ingested 12 tasks created — SEE IN 3D",
        "tps": 0,
    },
]

def write_signal(scenario, env):
    """Write one scripted scenario, marked as a fixture, and return it."""
    payload = {
        "layer": scenario["layer"],
        "model": scenario["model"],
        "tool": scenario.get("tool"),
        "chunks": scenario.get("chunks"),
        "tasks_created": scenario.get("tasks_created"),
        "app": scenario.get("app"),
        "note": "Demo: " + scenario["note"],
        "tps": scenario.get("tps") or "-",
        "fixture": True,
        "request_id": f"demo-{env}-{int(time.time())}",
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "env": env,
        "server_env": env,
        "isolation": "DEV→DEV / PROD→PROD",
    }
    payload = {k: v for k, v in payload.items() if v is not None}
    _atomic_write_json(SIGNAL_PATH, payload)
    return payload


def main():
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--env", choices=["dev"], default="dev")
    p.add_argument("--interval", type=float, default=1.5)
    p.add_argument("--once", action="store_true", help="write one signal and exit")
    args = p.parse_args()

    env = args.env
    if os.environ.get("OPENCLAW_AI_INTELLIGENCE_ENVIRONMENT", "").strip().lower() in {"production", "prod"}:
        sys.exit("refusing: demo signals never run on PROD")
    print(f"Jarvis demo signal writer — env={env} path={SIGNAL_PATH} interval={args.interval}s")
    print(f"Writing demo signals cycling through {len(SCENARIOS)} scenarios...")

    if args.once:
        s = SCENARIOS[int(time.time()) % len(SCENARIOS)]
        payload = write_signal(s, env)
        print(json.dumps(payload, indent=2))
        return

    idx = 0
    while True:
        scenario = SCENARIOS[idx % len(SCENARIOS)]
        payload = write_signal(scenario, env)
        print(f"[{datetime.now().strftime('%H:%M:%S')}] {env.upper()} {payload['layer']:20s} {scenario['label']}")
        idx += 1
        time.sleep(args.interval)

if __name__ == "__main__":
    main()
