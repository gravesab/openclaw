// Read-only Jarvis subscriber for the DEV OpenClaw Gateway.
//
// Connects as an operator.read client from its own sandbox (HOME / OPENCLAW_HOME /
// OPENCLAW_STATE_DIR all point at JARVIS_GW_HOME, never the shared ~/.openclaw) and
// turns gateway `agent` events into Jarvis trace lines in OPENCLAW_TRACE_EVENTS_PATH.
// Only metadata is written: run ids, session keys, model ids, tool names, timings,
// and text lengths. Message, tool-argument, and tool-output text never leave here.
//
// Env: JARVIS_GW_HOME, OPENCLAW_GATEWAY_RUNTIME (path to the installed openclaw
// package's dist/plugin-sdk/gateway-runtime.js), JARVIS_GATEWAY_URL,
// OPENCLAW_DEV_GATEWAY_TOKEN, OPENCLAW_TRACE_EVENTS_PATH, JARVIS_CAPTURE_LOG (optional).

import fs from "node:fs";
import os from "node:os";

const ISO = process.env.JARVIS_GW_HOME;
if (
  !ISO ||
  process.env.HOME !== ISO ||
  process.env.OPENCLAW_HOME !== ISO ||
  process.env.OPENCLAW_STATE_DIR !== `${ISO}/.openclaw`
) {
  console.error("refusing: HOME, OPENCLAW_HOME and OPENCLAW_STATE_DIR must point at JARVIS_GW_HOME");
  process.exit(2);
}
if (os.hostname() !== "openclaw-dev-intel-trial") {
  console.error("refusing: jarvis gateway trace is DEV-only");
  process.exit(2);
}

const TRACE_PATH = process.env.OPENCLAW_TRACE_EVENTS_PATH || "/tmp/jarvis-trace.jsonl";
const CAPTURE_PATH = process.env.JARVIS_CAPTURE_LOG || "";
const CAPTURE_LIMIT = 400;
const MAX_TRACE_BYTES = 2_000_000;
const { GatewayClient } = await import(process.env.OPENCLAW_GATEWAY_RUNTIME);

let lastId = 0;
// Microsecond ids, matching tools/ai_intelligence/trace_events.py (exact in JS).
function nextId() {
  const now = Date.now() * 1000;
  lastId = now > lastId ? now : lastId + 1;
  return lastId;
}

function writeTrace(kind, fields) {
  const event = { id: nextId(), ts: new Date().toISOString(), kind, env: "dev", source: "gateway" };
  for (const [k, v] of Object.entries(fields)) if (v !== undefined && v !== null) event[k] = v;
  try {
    if (fs.existsSync(TRACE_PATH) && fs.statSync(TRACE_PATH).size > MAX_TRACE_BYTES) {
      fs.renameSync(TRACE_PATH, `${TRACE_PATH}.1`);
    }
    fs.appendFileSync(TRACE_PATH, `${JSON.stringify(event)}\n`, { mode: 0o644 });
  } catch (err) {
    console.error(`trace write failed: ${String(err)}`);
  }
}

// Shapes only (keys and enum-like values), for checking the mapping against live traffic.
let captured = 0;
const KEEP = new Set(["phase", "stream", "name", "kind", "status", "state", "provider", "model"]);
function shape(v, d = 0) {
  if (Array.isArray(v)) return `[${v.length}]`;
  if (!v || typeof v !== "object" || d > 2) return typeof v;
  return Object.fromEntries(
    Object.entries(v).map(([k, x]) => [k, KEEP.has(k) && typeof x !== "object" ? x : shape(x, d + 1)]),
  );
}
function capture(evt) {
  if (!CAPTURE_PATH || captured >= CAPTURE_LIMIT) return;
  captured += 1;
  fs.appendFileSync(CAPTURE_PATH, `${evt.event} ${JSON.stringify(shape(evt.payload))}\n`);
}

const runs = new Map(); // runId -> { startedAt, sessionKey, chars, tools: Map }
let client;

async function sessionModel(sessionKey) {
  if (!sessionKey) return {};
  try {
    const res = await client.request("sessions.list", { limit: 200, activeMinutes: 60 });
    const rows = Array.isArray(res?.sessions) ? res.sessions : [];
    const row = rows.find((r) => r && r.key === sessionKey);
    return row ? { provider: row.modelProvider || undefined, model: row.model || undefined } : {};
  } catch (err) {
    console.error(`sessions.list failed: ${String(err)}`);
    return {};
  }
}

async function onAgent(p) {
  const data = p.data || {};
  const runId = p.runId;
  if (!runId || p.isHeartbeat) return;
  let run = runs.get(runId);
  if (p.stream === "lifecycle" && data.phase === "start") {
    run = { startedAt: Number(data.startedAt) || p.ts, sessionKey: p.sessionKey, chars: 0, tools: new Map() };
    runs.set(runId, run);
    const m = { provider: data.provider, model: data.model, ...(await sessionModel(p.sessionKey)) };
    run.model = m.model;
    run.provider = m.provider;
    writeTrace("agent.run.start", {
      request_id: runId,
      app: p.sessionKey || "agent",
      session_key: p.sessionKey,
      provider: m.provider,
      model_id: m.model,
      spawned_by: p.spawnedBy,
    });
    return;
  }
  if (!run) return;
  if (p.stream === "assistant") {
    // `text` is the running reply (handles replace); fall back to summing deltas.
    if (typeof data.text === "string") run.chars = data.text.length;
    else if (typeof data.delta === "string") run.chars += data.delta.length;
    return;
  }
  if (p.stream === "tool" && (data.phase === "start" || data.phase === "result")) {
    const callId = String(data.toolCallId || data.name || "");
    if (data.phase === "start") {
      run.tools.set(callId, p.ts);
      writeTrace("agent.tool.start", { request_id: runId, app: run.sessionKey, tool: data.name, tool_call_id: callId });
    } else {
      const began = run.tools.get(callId);
      writeTrace("agent.tool.end", {
        request_id: runId,
        app: run.sessionKey,
        tool: data.name,
        tool_call_id: callId,
        status: data.isError ? "failed" : "success",
        duration_ms: began ? p.ts - began : undefined,
      });
    }
    return;
  }
  if (p.stream === "lifecycle" && (data.phase === "end" || data.phase === "error")) {
    runs.delete(runId);
    if (!run.model) Object.assign(run, await sessionModel(run.sessionKey));
    writeTrace("agent.run.end", {
      request_id: runId,
      app: run.sessionKey,
      provider: run.provider,
      model_id: run.model,
      status: data.phase === "error" ? "failed" : data.aborted ? "aborted" : "success",
      duration_ms: (Number(data.endedAt) || p.ts) - run.startedAt,
      response_chars: run.chars,
      error_type: data.phase === "error" ? "AgentRunError" : undefined,
    });
  }
}

client = new GatewayClient({
  url: process.env.JARVIS_GATEWAY_URL || "ws://127.0.0.1:19091",
  token: process.env.OPENCLAW_DEV_GATEWAY_TOKEN,
  clientName: "cli",
  mode: "cli",
  role: "operator",
  scopes: ["operator.read"],
  clientDisplayName: "jarvis-trace",
  onHelloOk: (h) => console.log(`connected protocol=${h.protocol} scopes=${(h.auth?.scopes || []).join(",")} server=${h.server?.version}`),
  onConnectError: (e) => console.error(`connect error: ${String(e)}`),
  onClose: (code, reason) => console.error(`closed ${code} ${reason}`),
  onEvent: (evt) => {
    if (evt.event === "tick" || evt.event === "health" || evt.event === "presence") return;
    capture(evt);
    if (evt.event === "agent") onAgent(evt.payload || {}).catch((err) => console.error(String(err)));
  },
});
client.start();
// Drop runs that never ended (crash/abort without lifecycle end) after 30 min.
setInterval(() => {
  const cutoff = Date.now() - 30 * 60_000;
  for (const [id, run] of runs) if (run.startedAt < cutoff) runs.delete(id);
}, 60_000).unref();
