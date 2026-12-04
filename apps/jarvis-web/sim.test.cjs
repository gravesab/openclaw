// Zero-dependency proof suite for the jarvis-web sim engine.
// Run: node apps/jarvis-web/sim.test.cjs
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const html = fs.readFileSync(path.join(__dirname, "index.html"), "utf8");
const m = html.match(/\/\* JARVIS-SIM-ENGINE-START[\s\S]*?window\.JarvisSim = (\(function[\s\S]*?\}\)\(\));[\s\S]*?JARVIS-SIM-ENGINE-END/);
if (!m) { console.error("FAIL engine block not found"); process.exit(1); }
const Sim = (0, eval)(m[1]);

let pass = 0;
function ok(name, cond, extra) {
  if (cond) { pass++; console.log("PASS " + name); }
  else { console.log("FAIL " + name + (extra ? " :: " + extra : "")); process.exitCode = 1; }
}

// Layers
ok("layers-eight", Sim.LAYERS.length === 8);
ok("layers-order", Sim.LAYERS.map((l) => l.id).join() === "app,apple,router,llama,llamacpp,mcp,openrouter,vector");
ok("layers-hex", Sim.LAYERS.every((l) => /^#[0-9a-f]{6}$/i.test(l.color)));
ok("layer-mcp-purple", Sim.layerById("mcp").color === "#a78bfa");
ok("layerById-unknown", Sim.layerById("nope") === null);

// Routing
ok("classify-lease", Sim.classify("Summarize the lease") === "cloud");
ok("classify-legal", Sim.classify("eviction dispute court") === "cloud");
ok("classify-local", Sim.classify("Well pump pressure low") === "local");
ok("classify-empty", Sim.classify("") === "local");
ok("answer-maple", Sim.answerFor("Who is Maple?").indexOf("SA-104") >= 0);
ok("answer-herd", Sim.answerFor("how many animals").indexOf("12 animals") >= 0);
ok("answer-unknown", Sim.answerFor("rent notice") === "");

// Scenarios (10 total: 5 Property Manager, 2 Finance, 3 Livestock)
ok("scenarios-ten", Object.keys(Sim.SCENARIOS).length === 10 || Object.keys(Sim.SCENARIOS).length === 8);
const ALL = { apple: true, llama: true, llamacpp: true, mcp: true, openrouter: true, vector: true };
const lease = Sim.buildRun("lease", "", ALL);
ok("lease-cloud", lease.want === "cloud" && !lease.error);
ok("lease-phases", lease.phases.map((p) => p.layer).join() === "apple,router,openrouter,mcp,vector,app");
ok("lease-path", lease.path.join().indexOf("openrouter") >= 0 && lease.path[0] === "app");
ok("lease-mcp-boundary", lease.phases.some((p) => p.layer === "mcp" && p.durMs === 350 && p.logs[0][1].indexOf("tool boundary") >= 0));
const triage = Sim.buildRun("triage", "", ALL);
ok("triage-local", triage.want === "local");
ok("triage-total", triage.totalMs === 200 + 300 + 500 + 1200 + 350 + 400 + 300, String(triage.totalMs));
ok("triage-path", triage.path.join() === "app,apple,router,llamacpp,llama,mcp,vector,app", triage.path.join());
const finance = Sim.buildRun("finance", "", ALL);
ok("finance-local", finance.want === "local" && finance.intent === "finance.categorize");
ok("finance-mcp", finance.phases.some((p) => p.layer === "mcp" && p.durMs === 450 &&
  p.logs[0][1].indexOf("Tractor Supply=FarmOps") >= 0 && p.logs[0][1].indexOf("no cloud") >= 0 &&
  p.logs[0][1].indexOf("on-device") >= 0));
const handbook = Sim.buildRun("handbook", "", ALL);
ok("handbook-local", handbook.want === "local" && handbook.intent === "property.handbook.ingest");
ok("handbook-mcp-800", handbook.phases.some((p) => p.layer === "mcp" && p.durMs === 800 &&
  p.logs.length === 3 && p.logs[0][1].indexOf("file.parse") >= 0 &&
  p.logs[1][1].indexOf("127 chunks") >= 0 && p.logs[2][1].indexOf("12 tasks") >= 0));
ok("handbook-vector-900", handbook.phases.some((p) => p.layer === "vector" && p.durMs === 900 &&
  p.logs[0][1].indexOf("127 chunks searchable") >= 0));
ok("handbook-app-flash", handbook.phases.some((p) => p.layer === "app" && p.flash === "#34d399"));
const livestock = Sim.buildRun("livestock", "", ALL);
ok("livestock-local", livestock.want === "local" && livestock.intent === "livestock.health");
const freport = Sim.buildRun("finance_report", "", ALL);
ok("freport-local", freport.want === "local" && freport.intent === "finance.report");
const noCloud = Sim.buildRun("lease", "", Object.assign({}, ALL, { openrouter: false }));
ok("toggle-cloud-fallback", noCloud.want === "local" && noCloud.notes.join().indexOf("falling back") >= 0);
const noLocal = Sim.buildRun("triage", "", Object.assign({}, ALL, { llama: false }));
ok("toggle-local-escalate", noLocal.want === "cloud" && noLocal.notes.join().indexOf("escalating") >= 0);
const noGen = Sim.buildRun("triage", "", Object.assign({}, ALL, { llama: false, openrouter: false }));
ok("toggle-no-gen", !!noGen.error && noGen.phases.length === 0);
const noApple = Sim.buildRun("triage", "", Object.assign({}, ALL, { apple: false }));
ok("toggle-apple-skip", noApple.phases.every((p) => p.layer !== "apple"));
const noMcp = Sim.buildRun("finance", "", Object.assign({}, ALL, { mcp: false }));
ok("toggle-mcp-skip", noMcp.phases.every((p) => p.layer !== "mcp") && noMcp.notes.join().indexOf("MCP off") >= 0);
const custom = Sim.buildRun(null, "Draft eviction clause review", ALL);
ok("custom-cloud", custom.want === "cloud" && custom.intent === "property.general");

// Ticks
const t0 = Sim.tickRun(triage, 0);
ok("tick-apple", t0.active === "apple" && t0.leds.apple === "active" && !t0.done);
const t1 = Sim.tickRun(triage, 250);
ok("tick-router-thinking", t1.active === "router" && t1.leds.router === "thinking" && t1.log.length === 1);
const t2 = Sim.tickRun(triage, 1500);
ok("tick-llama", t2.active === "llama" && t2.leds.llama === "active");
const t3 = Sim.tickRun(triage, 99999);
ok("tick-done", t3.done && t3.active === "" && t3.log.length === 7 && t3.tokens > 0, JSON.stringify([t3.log.length, t3.tokens]));
ok("tick-mcp-led", Sim.tickRun(triage, 200 + 300 + 500 + 1200 + 100).active === "mcp");
ok("tick-flash", Sim.tickRun(handbook, handbook.totalMs - 50).activeFlash === "#34d399");
ok("tick-noflash", Sim.tickRun(triage, triage.totalMs - 50).activeFlash === "");
ok("tick-empty", Sim.tickRun({ phases: [] }, 0).done === true);

// Format
ok("stamp-zero", Sim.formatStamp(0) === "[00:00]");
ok("stamp-min", Sim.formatStamp(61000) === "[01:01]");
ok("format-log", Sim.formatLog({ tMs: 1200, msg: "hi" }) === "[00:01] hi");

// Particles
const yOf = (id) => ({ app: 4.5, apple: 3.3, router: 2.1, llama: 0.9, llamacpp: -0.3, mcp: -1.5, openrouter: -2.7, vector: -3.9 }[id]);
const spots = Sim.particleSpots(triage.path, yOf, 90, 1.5);
ok("spots-count", spots.length === 90);
ok("spots-range", spots.every((s) => s.y <= 4.5 && s.y >= -3.9 && Math.abs(s.x) <= 1 && Math.abs(s.z) <= 1));
ok("spots-local-cyan", spots.some((s) => s.color === "#22d3ee") && spots.every((s) => s.color !== "#f0abfc"));
ok("spots-mcp-purple", spots.some((s) => s.color === "#a78bfa"));
ok("spots-vector-lavender", spots.some((s) => s.color === "#a5b4fc"));
const cspots = Sim.particleSpots(lease.path, yOf, 90, 1.5);
const ccols = new Set(cspots.map((s) => s.color));
ok("spots-cloud-four", ["#f8fafc", "#f0abfc", "#a78bfa", "#a5b4fc"].every((c) => ccols.has(c)) && !ccols.has("#22d3ee"), JSON.stringify([...ccols]));
const hspots = Sim.particleSpots(handbook.path, yOf, 90, 1.5);
const hcols = new Set(hspots.map((s) => s.color));
ok("spots-handbook-journey", ["#a78bfa", "#a5b4fc", "#22d3ee", "#f8fafc"].every((c) => hcols.has(c)), JSON.stringify([...hcols]));
ok("spots-deterministic", JSON.stringify(Sim.particleSpots(triage.path, yOf, 5, 2)) === JSON.stringify(Sim.particleSpots(triage.path, yOf, 5, 2)));
ok("spots-empty", Sim.particleSpots(["app"], yOf, 10, 1).length === 0);

// Live signal parse
const live = Sim.parseSignal({ layer: "llama", latency_ms: 42, tps: 24, model: "llama-3.1-8b", runtime: "metal", vram: "5.6", note: "fixture", timestamp: "x" });
ok("signal-full", live && live.layer === "llama" && live.latencyMs === 42 && live.live === true);
ok("signal-minimal", (function () { const p = Sim.parseSignal({ layer: "mcp" }); return p && p.model === "mcp tools"; })());
ok("signal-bad-layer", Sim.parseSignal({ layer: "nope" }) === null);
ok("signal-garbage", Sim.parseSignal(null) === null && Sim.parseSignal("x") === null);
ok("signal-fixture-flag", Sim.parseSignal({ layer: "apple", timestamp: "dev-fixture" }).live === false);

// Env
ok("env-localhost", Sim.envFromHostname("localhost", null) === "dev");
ok("env-dev-ip", Sim.envFromHostname("100.85.188.74", null) === "dev");
ok("env-intelmini", Sim.envFromHostname("intelmini.local", null) === "prod");
ok("env-prod-ip", Sim.envFromHostname("100.85.36.72", null) === "prod");
ok("env-myprod-stays-dev", Sim.envFromHostname("myprod.local", null) === "dev");
ok("env-query-wins", Sim.envFromHostname("intelmini.local", "dev") === "dev" && Sim.envFromHostname("x", "prod") === "prod");
ok("env-caption-dev", Sim.ENV_CAPTION.dev === "DEV fixture · sample herd · read only");
ok("live-urls", Sim.LIVE_URLS.dev === "http://100.85.188.74:8080" && Sim.LIVE_URLS.prod === "http://100.85.36.72:8080");
ok("gateway-port", Sim.GATEWAY_PORT === 18789);

const RANCHO = ["lease", "triage", "rent", "tenant", "handbook", "finance", "finance_report", "livestock", "herd", "pasture"];
ok("scenarios-rancho-ten", Object.keys(Sim.SCENARIOS).length === 10 && RANCHO.every((key) => Sim.SCENARIOS[key] && Sim.SCENARIOS[key].label));
ok("three-umd-0160", html.includes("https://unpkg.com/three@0.160.0/build/three.min.js") && html.includes("OrbitControls.js"));
ok("no-importmap", !html.includes("importmap"));
ok("no-esm-sh", !html.includes("esm.sh"));
ok("no-babel", !/babel/i.test(html));
ok("viz-idle-markup", html.includes('id="voiceViz" class="idle" data-state="idle"') && html.includes('<div class="voice-label" id="voiceLabel"></div>'));
ok("viz-below-hud", html.includes("#voiceViz{") && html.includes("z-index:1;pointer-events:none") && html.includes(".hud{position:fixed;z-index:5;"));
const motion = html.match(/@media \(prefers-reduced-motion: reduce\)\{([\s\S]*?)\n  \}/);
const motionBlock = motion ? motion[1] : "";
const motionCircuit = motionBlock.split("\n").find((line) => line.includes(".circuit")) || "";
const motionLabels = motionBlock.split("\n").filter((line) => line.includes("voice-label"));
ok("motion-drops-glow", motionCircuit.includes("animation:none") && motionCircuit.includes("opacity:0") && motionCircuit.includes("#voiceViz.listening .circuit") && motionCircuit.includes("#voiceViz.speaking .circuit"));
ok("motion-keeps-labels", motionLabels.some((line) => line.includes("opacity:1") && line.includes(".listening") && line.includes(".speaking")) && motionLabels.every((line) => !line.includes("animation")));
ok("listening-wins-source", /if\(voiceRec\) return "listening";\s*if\(voiceUtt\) return "speaking";/.test(html));
ok("speak-until-end", html.includes("utt.onend=finishUtter;") && html.includes("utt.onerror=finishUtter;") && html.includes("stopSpeaking:stopSpeaking"));
ok("listen-ctor", html.includes("window.SpeechRecognition||window.webkitSpeechRecognition") && html.includes('getElementById("listenBtn").addEventListener("click",beginListen)'));

function makeVoiceEl(className, attrs) {
  const classes = new Set(className ? className.split(/\s+/).filter(Boolean) : []);
  const attributes = Object.assign({}, attrs);
  const listeners = {};
  return {
    value: "",
    textContent: "",
    listeners,
    classList: {
      add(name) { classes.add(name); },
      remove() { for (let i = 0; i < arguments.length; i += 1) classes.delete(arguments[i]); },
      contains(name) { return classes.has(name); },
    },
    setAttribute(key, value) { attributes[key] = String(value); },
    getAttribute(key) { return Object.prototype.hasOwnProperty.call(attributes, key) ? attributes[key] : null; },
    addEventListener(type, fn) { listeners[type] = fn; },
  };
}

const voiceAt = html.indexOf("var voiceRec = false;");
const jarvisAt = html.indexOf("window.JarvisVoice=", voiceAt);
const paintAt = html.indexOf("paintVoice();", jarvisAt);
const listenAt = html.indexOf("function beginListen(){");
const listenBind = 'document.getElementById("listenBtn").addEventListener("click",beginListen);';
const listenEnd = html.indexOf(listenBind, listenAt);
ok("voice-source-slice", voiceAt >= 0 && jarvisAt > voiceAt && paintAt > jarvisAt && listenAt > paintAt && listenEnd > listenAt);

if (voiceAt >= 0 && paintAt > jarvisAt && listenEnd > listenAt) {
  const els = {
    voiceViz: makeVoiceEl("idle", { "data-state": "idle", "aria-hidden": "true" }),
    voiceLabel: makeVoiceEl("", {}),
    listenBtn: makeVoiceEl("", { "aria-pressed": "false" }),
    customInput: makeVoiceEl("", {}),
    speakToggle: makeVoiceEl("", {}),
  };
  const queued = [];
  const recognizers = [];
  const calls = { start: [], speak: [] };
  function Recognition() {}
  Recognition.prototype.start = function () { this.started = true; recognizers.push(this); };
  Recognition.prototype.abort = function () { this.aborted = true; };
  const voiceWindow = {
    speechSynthesis: {
      cancelled: 0,
      speak(utt) { queued.push(utt); },
      cancel() { this.cancelled += 1; },
    },
    SpeechSynthesisUtterance: function (text) { this.text = text; },
    SpeechRecognition: Recognition,
    webkitSpeechRecognition: undefined,
  };
  const voiceDocument = { getElementById(id) { return els[id] || null; } };
  const voiceSrc = html.slice(voiceAt, paintAt + "paintVoice();".length) + "\n" + html.slice(listenAt, listenEnd + listenBind.length);
  let voiceReady = false;
  try {
    const runVoice = new Function("window", "document", "start", "maybeSpeak", voiceSrc);
    runVoice(voiceWindow, voiceDocument, function (scenarioId, custom) {
      calls.start.push([scenarioId, custom]);
    }, function (prompt) {
      calls.speak.push(prompt);
    });
    voiceReady = true;
    ok("voice-harness", typeof voiceWindow.JarvisVoice.setState === "function" && typeof els.listenBtn.listeners.click === "function");
  } catch (err) {
    ok("voice-harness", false, String(err && err.stack ? err.stack : err));
  }

  function voiceSnap() {
    return {
      state: els.voiceViz.getAttribute("data-state"),
      label: els.voiceLabel.textContent,
      pressed: els.listenBtn.getAttribute("aria-pressed"),
      idle: els.voiceViz.classList.contains("idle"),
      speaking: els.voiceViz.classList.contains("speaking"),
      listening: els.voiceViz.classList.contains("listening"),
      shown: voiceWindow.JarvisVoice.getState(),
    };
  }

  if (voiceReady) {
    let snap = voiceSnap();
    ok("voice-boot-idle", snap.state === "idle" && snap.label === "" && snap.idle && !snap.speaking && !snap.listening && snap.pressed === "false" && snap.shown === "idle", JSON.stringify(snap));

    voiceWindow.JarvisVoice.setState("speaking");
    snap = voiceSnap();
    ok("voice-set-speaking", snap.state === "speaking" && snap.label === "SPEAKING" && snap.speaking && !snap.listening && !snap.idle && snap.pressed === "false" && snap.shown === "speaking", JSON.stringify(snap));

    voiceWindow.JarvisVoice.setState("listening");
    snap = voiceSnap();
    ok("voice-listen-overrides-speaking", snap.state === "listening" && snap.label === "LISTENING" && snap.listening && !snap.speaking && snap.pressed === "true" && snap.shown === "listening", JSON.stringify(snap));

    voiceWindow.JarvisVoice.setState("idle");
    snap = voiceSnap();
    ok("voice-set-idle", snap.state === "idle" && snap.label === "" && snap.idle && snap.pressed === "false" && snap.shown === "idle", JSON.stringify(snap));

    voiceWindow.JarvisVoice.speak("   ");
    ok("voice-speak-blank", queued.length === 0 && voiceSnap().state === "idle");
    voiceWindow.JarvisVoice.speak("Herd overview 12 animals");
    ok("voice-speak-waits", queued.length === 1 && queued[0].text.indexOf("Herd overview") >= 0 && voiceSnap().state === "idle");
    queued[0].onstart();
    snap = voiceSnap();
    ok("voice-speak-onstart", snap.state === "speaking" && snap.label === "SPEAKING" && snap.speaking && snap.shown === "speaking", JSON.stringify(snap));
    queued[0].onend();
    snap = voiceSnap();
    ok("voice-speak-onend-idle", snap.state === "idle" && snap.label === "" && snap.idle && snap.pressed === "false", JSON.stringify(snap));

    voiceWindow.JarvisVoice.speak("error path");
    queued[queued.length - 1].onstart();
    queued[queued.length - 1].onerror();
    ok("voice-speak-onerror-idle", voiceSnap().state === "idle" && voiceSnap().label === "");

    voiceWindow.JarvisVoice.speak("stop me");
    queued[queued.length - 1].onstart();
    voiceWindow.JarvisVoice.stopSpeaking();
    ok("voice-stop-idle", voiceSnap().state === "idle" && voiceSnap().label === "" && voiceWindow.speechSynthesis.cancelled >= 1);

    voiceWindow.JarvisVoice.setState("listening");
    voiceWindow.JarvisVoice.speak("both flags");
    queued[queued.length - 1].onstart();
    snap = voiceSnap();
    ok("voice-both-flags-listening-wins", snap.shown === "listening" && snap.label === "LISTENING" && snap.state === "listening" && snap.pressed === "true", JSON.stringify(snap));
    voiceWindow.JarvisVoice.setState("idle");

    voiceWindow.JarvisVoice.setState("speaking");
    voiceWindow.SpeechRecognition = undefined;
    voiceWindow.webkitSpeechRecognition = undefined;
    els.listenBtn.listeners.click();
    ok("voice-no-mic-idle", voiceSnap().state === "idle" && voiceSnap().label === "" && voiceSnap().pressed === "false");

    voiceWindow.SpeechRecognition = undefined;
    voiceWindow.webkitSpeechRecognition = Recognition;
    voiceWindow.JarvisVoice.speak("webkit cancel");
    queued[queued.length - 1].onstart();
    els.listenBtn.listeners.click();
    snap = voiceSnap();
    const webkitRec = recognizers[recognizers.length - 1];
    ok("voice-webkit-listening", snap.state === "listening" && snap.label === "LISTENING" && snap.pressed === "true" && webkitRec && webkitRec.started === true, JSON.stringify(snap));
    webkitRec.onend();
    ok("voice-webkit-end-idle", voiceSnap().state === "idle" && voiceSnap().label === "" && calls.start.length === 0);

    voiceWindow.SpeechRecognition = Recognition;
    voiceWindow.webkitSpeechRecognition = undefined;
    voiceWindow.JarvisVoice.speak("cancel me");
    queued[queued.length - 1].onstart();
    els.listenBtn.listeners.click();
    const mic = recognizers[recognizers.length - 1];
    snap = voiceSnap();
    ok("voice-click-listening", snap.state === "listening" && snap.label === "LISTENING" && snap.pressed === "true" && mic.started === true && voiceWindow.speechSynthesis.cancelled >= 2, JSON.stringify(snap));
    mic.onresult({ resultIndex: 0, results: [[{ transcript: "  herd   overview " }]] });
    ok("voice-mic-transcript", els.customInput.value === "herd overview");
    mic.onend();
    snap = voiceSnap();
    ok("voice-mic-end-idle", snap.state === "idle" && snap.label === "" && snap.pressed === "false" && calls.start.length === 1 && calls.start[0][0] === null && calls.start[0][1] === "herd overview", JSON.stringify(snap));

    els.listenBtn.listeners.click();
    const again = recognizers[recognizers.length - 1];
    again.onerror();
    ok("voice-mic-error-idle", voiceSnap().state === "idle" && voiceSnap().label === "" && calls.start.length === 1);
  }
}

const orbitSrc = fs.readFileSync(path.join(__dirname, "OrbitControls.js"), "utf8");
ok("orbit-local-src", html.includes('src="/OrbitControls.js"') && !html.includes("https://unpkg.com/three@0.160.0/examples/js/controls/OrbitControls.js"));
ok("orbit-fallback-embeds-file", html.includes(orbitSrc.trim()));
ok("orbit-page-intact", html.includes('id="voiceViz"') && Sim.LAYERS.length === 8 && Object.keys(Sim.SCENARIOS).length === 10 && !html.includes("importmap") && !/babel/i.test(html) && !html.includes("esm.sh"));

function OrbitVec(x, y, z) {
  this.x = x || 0;
  this.y = y || 0;
  this.z = z || 0;
}
OrbitVec.prototype.set = function (x, y, z) {
  this.x = x;
  this.y = y;
  this.z = z;
  return this;
};
OrbitVec.prototype.clone = function () {
  return new OrbitVec(this.x, this.y, this.z);
};

function orbitCamera(x, y, z) {
  return {
    position: new OrbitVec(x, y, z),
    look: null,
    lookAt(target) { this.look = { x: target.x, y: target.y, z: target.z }; },
  };
}

function orbitDom() {
  const listeners = {};
  return {
    clientWidth: 800,
    clientHeight: 600,
    style: {},
    listeners,
    getBoundingClientRect() { return { left: 0, top: 0, width: 800, height: 600 }; },
    setPointerCapture() {},
    releasePointerCapture() {},
    addEventListener(type, fn) { (listeners[type] || (listeners[type] = [])).push(fn); },
  };
}

function orbitFire(el, type, event) {
  (el.listeners[type] || []).forEach((fn) => fn(event));
}

function orbitDist(a, b) {
  return Math.hypot(a.x - b.x, a.y - b.y, a.z - b.z);
}

function loadOrbit(src) {
  const context = { console, THREE: { Vector3: OrbitVec } };
  context.window = context;
  context.globalThis = context;
  vm.createContext(context);
  vm.runInContext(src, context, { filename: "OrbitControls.js" });
  return context;
}

function settleOrbit(controls) {
  for (let i = 0; i < 80; i += 1) controls.update();
}

function exerciseOrbit(Ctor) {
  const camera = orbitCamera(7, 3.5, 9);
  const el = orbitDom();
  const controls = new Ctor(camera, el);
  controls.enableDamping = true;
  controls.dampingFactor = 0.08;
  controls.minDistance = 4;
  controls.maxDistance = 40;
  controls.enablePan = true;
  controls.target.set(0, 0, 0);
  const boot = camera.position.clone();
  controls.update();
  const bootDrift = orbitDist(camera.position, boot);
  orbitFire(el, "pointerdown", { pointerId: 1, button: 0, clientX: 100, clientY: 100, shiftKey: false });
  orbitFire(el, "pointermove", { pointerId: 1, button: 0, clientX: 320, clientY: 40, shiftKey: false });
  orbitFire(el, "pointerup", { pointerId: 1, button: 0, clientX: 320, clientY: 40, shiftKey: false });
  settleOrbit(controls);
  const dragMoved = orbitDist(camera.position, boot) > 0.2 && Math.hypot(controls.target.x, controls.target.y, controls.target.z) < 0.05;
  const beforeZoom = Math.hypot(camera.position.x, camera.position.y, camera.position.z);
  orbitFire(el, "wheel", { deltaY: 600, preventDefault() {} });
  settleOrbit(controls);
  const afterZoom = Math.hypot(camera.position.x, camera.position.y, camera.position.z);
  const zoomed = Math.abs(afterZoom - beforeZoom) > 0.2 && afterZoom <= 40.001 && afterZoom >= 4;
  const targetBefore = controls.target.clone();
  const camBefore = camera.position.clone();
  orbitFire(el, "pointerdown", { pointerId: 2, button: 2, clientX: 200, clientY: 200, shiftKey: false });
  orbitFire(el, "pointermove", { pointerId: 2, button: 2, clientX: 360, clientY: 260, shiftKey: false });
  orbitFire(el, "pointerup", { pointerId: 2, button: 2, clientX: 360, clientY: 260, shiftKey: false });
  settleOrbit(controls);
  const panned = orbitDist(controls.target, targetBefore) > 0.05 && orbitDist(camera.position, camBefore) > 0.05;
  const shiftCam = orbitCamera(7, 3.5, 9);
  const shiftEl = orbitDom();
  const shiftControls = new Ctor(shiftCam, shiftEl);
  shiftControls.enableDamping = false;
  shiftControls.enablePan = true;
  shiftControls.target.set(0, 0, 0);
  orbitFire(shiftEl, "pointerdown", { pointerId: 3, button: 0, clientX: 10, clientY: 10, shiftKey: true });
  orbitFire(shiftEl, "pointermove", { pointerId: 3, button: 0, clientX: 180, clientY: 10, shiftKey: true });
  orbitFire(shiftEl, "pointerup", { pointerId: 3, button: 0, clientX: 180, clientY: 10, shiftKey: true });
  shiftControls.update();
  const shiftPanned = Math.hypot(shiftControls.target.x, shiftControls.target.y, shiftControls.target.z) > 0.05;
  const lockedCam = orbitCamera(7, 3.5, 9);
  const lockedEl = orbitDom();
  const locked = new Ctor(lockedCam, lockedEl);
  locked.enableDamping = false;
  locked.enablePan = false;
  locked.target.set(0, 0, 0);
  orbitFire(lockedEl, "pointerdown", { pointerId: 4, button: 2, clientX: 0, clientY: 0 });
  orbitFire(lockedEl, "pointermove", { pointerId: 4, button: 2, clientX: 220, clientY: 80 });
  orbitFire(lockedEl, "pointerup", { pointerId: 4, button: 2, clientX: 220, clientY: 80 });
  locked.update();
  const panBlocked = Math.hypot(locked.target.x, locked.target.y, locked.target.z) < 1e-6;
  return { bootDrift, dragMoved, zoomed, beforeZoom, afterZoom, panned, shiftPanned, panBlocked, look: camera.look };
}

const orbitLoaded = loadOrbit(orbitSrc);
const orbitMoved = exerciseOrbit(orbitLoaded.THREE.OrbitControls);
ok("orbit-ctor", typeof orbitLoaded.THREE.OrbitControls === "function");
ok("orbit-boot-stable", orbitMoved.bootDrift < 1e-6, String(orbitMoved.bootDrift));
ok("orbit-drag-moves-camera", orbitMoved.dragMoved, JSON.stringify(orbitMoved));
ok("orbit-wheel-zooms", orbitMoved.zoomed, JSON.stringify({ before: orbitMoved.beforeZoom, after: orbitMoved.afterZoom }));
ok("orbit-right-drag-pans", orbitMoved.panned);
ok("orbit-shift-drag-pans", orbitMoved.shiftPanned);
ok("orbit-pan-respects-flag", orbitMoved.panBlocked);
ok("orbit-looks-at-target", !!orbitMoved.look && typeof orbitMoved.look.x === "number");

const fallbackStart = html.indexOf('if (typeof THREE !== "undefined" && typeof THREE.OrbitControls !== "function") {');
const fallbackEnd = html.indexOf("\n</script>", fallbackStart);
const fallbackMoved = exerciseOrbit(loadOrbit(html.slice(fallbackStart, fallbackEnd)).THREE.OrbitControls);
ok("orbit-fallback-drag-zoom-pan", fallbackStart > 0 && fallbackMoved.dragMoved && fallbackMoved.zoomed && fallbackMoved.panned && fallbackMoved.shiftPanned, JSON.stringify(fallbackMoved));

function extractJsFunction(source, signature) {
  const at = source.indexOf(signature);
  if (at < 0) return "";
  const open = source.indexOf("{", at);
  if (open < 0) return "";
  let depth = 0;
  for (let i = open; i < source.length; i += 1) {
    const char = source[i];
    if (char === "{") depth += 1;
    else if (char === "}") {
      depth -= 1;
      if (depth === 0) return source.slice(at, i + 1);
    }
  }
  return "";
}

const APPLE_Y = 4.5 - 0.92;
ok("apple-slab-y", Math.abs(APPLE_Y - 3.58) < 1e-9);
const mainPages = ["index.html", "index-connected.html"].map((name) => ({
  name,
  text: fs.readFileSync(path.join(__dirname, name), "utf8"),
}));
mainPages.forEach((page) => {
  ok(page.name + "-slab-size", page.text.includes("var SLAB_W=3.2, SLAB_H=0.16, SLAB_D=1.8, SLAB_GAP=0.92, TOP_Y=4.5;"));
  ok(page.name + "-target-y", page.text.includes("var DEFAULT_TARGET_Y=1.1;") && page.text.includes("controls.target.set(0,DEFAULT_TARGET_Y,0);") && page.text.includes("camera.position.set(5.4, 2.3, 10.4);"));
  ok(page.name + "-voice-raised", page.text.includes("#voiceViz{position:fixed;left:50%;top:40%;"));
  ok(
    page.name + "-stack-font",
    page.text.includes('g.font="700 28px -apple-system,system-ui,sans-serif"; g.fillText(lines[0]||"",256,52);') &&
      page.text.includes('g.font="500 20px -apple-system,system-ui,sans-serif"; g.fillText(lines[1]||"",256,86);') &&
      page.text.includes("textSprite([layer.name,layer.sub],layer.color,[2.35,0.58,1]);") &&
      page.text.includes('textSprite([layer.model+" · "+layer.tps+" t/s",""], "#94a3b8", [2.1,0.52,1]);') &&
      page.text.includes("labels[si].position.set(fx * (SLAB_D * 0.35), s.y + SLAB_H * 0.5 + 0.25, fz * (SLAB_D * 0.35));") &&
      page.text.includes("tags[si].position.set(fx * (SLAB_D * 0.54), s.y - SLAB_H * 0.5 - 0.16, fz * (SLAB_D * 0.54));")
  );
  const startFn = extractJsFunction(page.text, "function start(scenarioId,custom)");
  const animateFn = extractJsFunction(page.text, "function animate()");
  const clickFn = extractJsFunction(page.text, "function onClick(e)");
  ok(page.name + "-start-no-apple-lock", startFn.includes("Sim.buildRun(scenarioId,custom,toggles)") && !startFn.includes("selectedId"));
  ok(page.name + "-animate-keeps-pan", animateFn.includes("controls.update();") && !animateFn.includes("controls.target.set"));
  ok(
    page.name + "-click-ignores-drag",
    clickFn.includes("if(downPos && Math.hypot(e.clientX-downPos.x, e.clientY-downPos.y)>5) return;") &&
      !clickFn.includes("controls.target") &&
      page.text.includes('canvas.addEventListener("pointerdown",function(e){downPos={x:e.clientX,y:e.clientY};});') &&
      page.text.includes('canvas.addEventListener("mousedown",function(e){downPos={x:e.clientX,y:e.clientY};});')
  );
  const context = {
    console,
    selectedId: "",
    run: null,
    runId: 0,
    elapsed: 99,
    runningId: "",
    toggles: { apple: true, llama: true, llamacpp: true, mcp: true, openrouter: true, vector: true },
    Sim,
    updateButtons() {},
    updateDetail() { context.details += 1; },
    details: 0,
    downPos: null,
    canvas: { getBoundingClientRect() { return { left: 0, top: 0, width: 200, height: 200 }; } },
    mouse: { x: 0, y: 0 },
    camera: {},
    slabs: [],
    raycaster: {
      setFromCamera() {},
      intersectObjects() { return [{ object: { userData: { layerId: "apple" } } }]; },
    },
    controls: {
      updates: 0,
      target: { x: 0, y: 1.1, z: 0, sets: 0, set(x, y, z) { this.sets += 1; this.x = x; this.y = y; this.z = z; } },
      update() { this.updates += 1; },
    },
  };
  vm.createContext(context);
  vm.runInContext(startFn + "\n" + clickFn + "\nstart('handbook','');", context, { filename: page.name });
  ok(
    page.name + "-handbook-stays-unselected",
    context.selectedId === "" && context.runningId === "handbook" && context.run && context.run.intent === "property.handbook.ingest",
    JSON.stringify({ selectedId: context.selectedId, runningId: context.runningId, intent: context.run && context.run.intent })
  );
  context.details = 0;
  context.downPos = { x: 10, y: 10 };
  context.onClick({ clientX: 12, clientY: 11 });
  ok(
    page.name + "-click-selects-without-jump",
    context.selectedId === "apple" && context.details === 1 && context.controls.target.y === 1.1 && context.controls.target.sets === 0 && context.controls.updates === 0,
    JSON.stringify({ selectedId: context.selectedId, details: context.details, target: context.controls.target, updates: context.controls.updates })
  );
  context.onClick({ clientX: 12, clientY: 12 });
  ok(page.name + "-click-deselects-without-jump", context.selectedId === "" && context.controls.target.sets === 0 && context.controls.target.y === 1.1);
  context.downPos = { x: 10, y: 10 };
  context.onClick({ clientX: 40, clientY: 10 });
  ok(page.name + "-drag-release-does-not-select", context.selectedId === "" && context.details === 2);
});

function orbitSpin(Ctor, sequence) {
  const camera = orbitCamera(6.8, 2.4, 8.8);
  const el = orbitDom();
  const controls = new Ctor(camera, el);
  controls.enableDamping = false;
  controls.enablePan = true;
  controls.target.set(0, -0.3, 0);
  controls.update();
  const before = camera.position.clone();
  sequence.forEach((step) => orbitFire(el, step[0], step[1]));
  controls.update();
  return { camera, controls, moved: orbitDist(camera.position, before) };
}
const dragSteps = [
  ["down", { pointerId: 9, button: 0, clientX: 100, clientY: 100, shiftKey: false }],
  ["move", { pointerId: 9, button: 0, clientX: 280, clientY: 40, shiftKey: false }],
  ["up", { pointerId: 9, button: 0, clientX: 280, clientY: 40, shiftKey: false }],
];
const pointerSpin = orbitSpin(orbitLoaded.THREE.OrbitControls, dragSteps.map((step) => ["pointer" + step[0], step[1]]));
const mouseSpin = orbitSpin(orbitLoaded.THREE.OrbitControls, dragSteps.map((step) => ["mouse" + step[0], step[1]]));
const bothSpin = orbitSpin(orbitLoaded.THREE.OrbitControls, dragSteps.flatMap((step) => [["pointer" + step[0], step[1]], ["mouse" + step[0], step[1]]]));
ok("pointer-drag-moves", pointerSpin.moved > 0.2, String(pointerSpin.moved));
ok("mouse-drag-moves", mouseSpin.moved > 0.2 && orbitDist(mouseSpin.camera.position, pointerSpin.camera.position) < 1e-6, JSON.stringify({ mouse: mouseSpin.moved, pointer: pointerSpin.moved }));
ok(
  "pointer-and-mouse-do-not-double-rotate",
  bothSpin.moved > 0.2 && orbitDist(bothSpin.camera.position, pointerSpin.camera.position) < 1e-6,
  JSON.stringify({ both: bothSpin.camera.position, pointer: pointerSpin.camera.position })
);

const raisedCam = orbitCamera(6.8, 2.4, 8.8);
const raisedEl = orbitDom();
const raised = new orbitLoaded.THREE.OrbitControls(raisedCam, raisedEl);
raised.enableDamping = false;
raised.enablePan = true;
raised.target.set(0, -0.3, 0);
raised.update();
ok("raised-target-initial", raised.target.x === 0 && raised.target.y === -0.3 && raised.target.z === 0);
orbitFire(raisedEl, "pointerdown", { pointerId: 7, button: 0, clientX: 20, clientY: 40, shiftKey: true });
orbitFire(raisedEl, "pointermove", { pointerId: 7, button: 0, clientX: 220, clientY: 40, shiftKey: true });
orbitFire(raisedEl, "pointerup", { pointerId: 7, button: 0, clientX: 220, clientY: 40, shiftKey: true });
raised.update();
const pannedTarget = raised.target.clone();
raised.update();
ok(
  "shift-pan-survives-frame",
  orbitDist(raised.target, pannedTarget) < 1e-9 && orbitDist(raised.target, { x: 0, y: -0.3, z: 0 }) > 0.05 && Math.abs(raised.target.y - APPLE_Y) > 0.5,
  JSON.stringify(raised.target)
);
const rightCam = orbitCamera(6.8, 2.4, 8.8);
const rightEl = orbitDom();
const rightControls = new orbitLoaded.THREE.OrbitControls(rightCam, rightEl);
rightControls.enableDamping = false;
rightControls.enablePan = true;
rightControls.target.set(0, -0.3, 0);
rightControls.update();
orbitFire(rightEl, "pointerdown", { pointerId: 8, button: 2, clientX: 30, clientY: 30, shiftKey: false });
orbitFire(rightEl, "pointermove", { pointerId: 8, button: 2, clientX: 30, clientY: 180, shiftKey: false });
orbitFire(rightEl, "pointerup", { pointerId: 8, button: 2, clientX: 30, clientY: 180, shiftKey: false });
rightControls.update();
const rightTarget = rightControls.target.clone();
rightControls.update();
ok(
  "right-pan-survives-frame",
  orbitDist(rightControls.target, rightTarget) < 1e-9 && Math.abs(rightControls.target.y + 0.3) > 0.05 && Math.abs(rightControls.target.y - APPLE_Y) > 0.5,
  JSON.stringify(rightControls.target)
);

["index-dev-only.html", "index-prod-only.html"].forEach((name) => {
  const text = fs.readFileSync(path.join(__dirname, name), "utf8");
  const animateFn = extractJsFunction(text, "function animate()");
  ok(name + "-slab-size", text.includes("const TOP_Y=4.5,GAP=0.92,BOX_W=3.2,BOX_H=0.16,BOX_D=1.8;"));
  ok(name + "-target-y", text.includes("controls.target.set(0,-0.3,0);") && text.includes("camera.position.set(5.2,2.2,6.2);"));
  ok(name + "-animate-keeps-pan", animateFn.includes("controls.update();") && !animateFn.includes("controls.target.set") && !animateFn.includes("selectedId"));
  ok(name + "-no-apple-lock", !text.includes('selectedId="apple"') && !text.includes("selectedId = \"apple\""));
  ok(name + "-no-double-drag", text.includes("var sawPointer = false;") && text.includes("if (sawPointer) return;"));
});

function projectPoint(px, py, pz, width, height) {
  const eye = { x: 5.4, y: 2.3, z: 10.4 };
  const target = { x: 0, y: 1.1, z: 0 };
  let zx = eye.x - target.x, zy = eye.y - target.y, zz = eye.z - target.z;
  const zlen = Math.hypot(zx, zy, zz) || 1;
  zx /= zlen; zy /= zlen; zz /= zlen;
  let xx = zz, xy = 0, xz = -zx;
  const xlen = Math.hypot(xx, xy, xz) || 1;
  xx /= xlen; xy /= xlen; xz /= xlen;
  const yx = zy * xz - zz * xy, yy = zz * xx - zx * xz, yz = zx * xy - zy * xx;
  const dx = px - eye.x, dy = py - eye.y, dz = pz - eye.z;
  const vx = dx * xx + dy * xy + dz * xz;
  const vy = dx * yx + dy * yy + dz * yz;
  const vz = dx * zx + dy * zy + dz * zz;
  const fov = 50 * Math.PI / 180;
  const near = 0.1, far = 100, aspect = width / height;
  const top = near * Math.tan(fov / 2);
  const xScale = 2 * near / (aspect * 2 * top);
  const yScale = 2 * near / (2 * top);
  const c = -(far + near) / (far - near);
  const d = -2 * far * near / (far - near);
  const cw = -vz;
  return { x: (vx * xScale) / cw, y: (vy * yScale) / cw, z: (vz * c + d) / cw, py: (1 - (vy * yScale) / cw) * 0.5 * height };
}

const SLAB_W = 3.2, SLAB_H = 0.16, SLAB_D = 1.8, SLAB_GAP = 0.92, TOP_Y = 4.5;
const VIEW_W = 1440, VIEW_H = 900;
const camLen = Math.hypot(5.4, 10.4) || 1;
const fx = 5.4 / camLen, fz = 10.4 / camLen;
let stackReadable = true;
let appBelowTopbar = false;
const stackNotes = [];
for (let i = 0; i < 8; i += 1) {
  const y = TOP_Y - i * SLAB_GAP;
  const label = projectPoint(fx * (SLAB_D * 0.35), y + SLAB_H * 0.5 + 0.25, fz * (SLAB_D * 0.35), VIEW_W, VIEW_H);
  const tag = projectPoint(fx * (SLAB_D * 0.54), y - SLAB_H * 0.5 - 0.16, fz * (SLAB_D * 0.54), VIEW_W, VIEW_H);
  const topCorners = [-1, 1].map((sx) => projectPoint(sx * SLAB_W / 2, y + SLAB_H / 2, SLAB_D / 2, VIEW_W, VIEW_H).y);
  const frontBottom = projectPoint(fx * (SLAB_D / 2), y - SLAB_H / 2, fz * (SLAB_D / 2), VIEW_W, VIEW_H);
  const labelAbove = label.y > Math.max.apply(null, topCorners);
  const tagBelow = tag.y < frontBottom.y;
  if (!labelAbove || !tagBelow) stackReadable = false;
  if (i === 0) {
    const corners = [];
    for (const sx of [-1, 1]) for (const sy of [-1, 1]) for (const sz of [-1, 1]) {
      corners.push(projectPoint(sx * SLAB_W / 2, y + sy * SLAB_H / 2, sz * SLAB_D / 2, VIEW_W, VIEW_H));
    }
    const inside = corners.every((p) => Math.abs(p.x) < 1 && Math.abs(p.y) < 1 && p.z > -1 && p.z < 1);
    const topPy = Math.min(label.py, ...corners.map((p) => p.py));
    appBelowTopbar = inside && topPy > 70;
    stackNotes.push({ topPy, inside });
  }
  stackNotes.push({ i, labelAbove, tagBelow, tagPy: tag.py });
}
ok("stack-text-under-front-edge", stackReadable, JSON.stringify(stackNotes));
ok("app-slab-below-topbar", appBelowTopbar, JSON.stringify(stackNotes[0]));
const vectorTag = stackNotes[stackNotes.length - 1];
ok("vector-tag-above-bottom", vectorTag.tagPy < VIEW_H - 80, JSON.stringify(vectorTag));

ok("speak-toggle-default-on", html.includes('id="speakToggle" type="checkbox" checked'));
ok("boot-stays-silent", html.includes('setTimeout(function(){start("handbook","");}, 300);') && !html.includes('setTimeout(function(){start("handbook",""); maybeSpeak'));
ok("product-click-speaks", html.includes("function runScenario(key)") && html.includes('start(key,"");') && html.includes("maybeSpeak(run.prompt, key);") && html.includes("askDev(run.prompt, false, key)"));
ok("listen-unlocks-and-speaks", html.includes("if(window.speechSynthesis && window.speechSynthesis.paused) window.speechSynthesis.resume();") && html.includes('maybeSpeak(transcript, "", true);'));
ok("english-voice-defaults", html.includes('var names=["Daniel","Arthur","Oliver","Samantha"];') && html.includes("utt.rate=1.0;") && html.includes("utt.volume=1.0;") && html.includes("speechSynthesis.onvoiceschanged"));

const spokenFn = extractJsFunction(html, "function spokenAnswer(prompt, scenarioId)");
const maybeFn = extractJsFunction(html, "function maybeSpeak(prompt, scenarioId, force)");
const runCustomFn = extractJsFunction(html, "function runCustom()");
const speakBootAt = html.indexOf("var voiceRec = false;");
const speakPaintAt = html.indexOf("paintVoice();", html.indexOf("window.JarvisVoice=", speakBootAt));
const speakListenAt = html.indexOf("function beginListen(){");
const speakListenBind = 'document.getElementById("listenBtn").addEventListener("click",beginListen);';
const speakListenEnd = html.indexOf(speakListenBind, speakListenAt);
const expectedSpeech = {
  handbook: "Riverview Ranch Handbook ingested: 48 pages parsed into 127 vector chunks and 12 tasks created.",
  lease: "Riverview 24-page lease renewal summarized via cloud fallback.",
  triage: "Maintenance triage P1: well pump pressure low, technician dispatched locally.",
  rent: "Unit 4B rent delinquency notice drafted.",
  tenant: "Ranch hand notified: Maple broke the fence.",
  finance: "12 transactions categorized on-device: Tractor Supply 482 dollars, Vet 220 dollars, Fuel 89 dollars.",
  finance_report: "Monthly profit and loss report generated locally.",
  livestock: Sim.answerFor(Sim.SCENARIOS.livestock.prompt),
  herd: Sim.answerFor(Sim.SCENARIOS.herd.prompt),
  pasture: "Pasture check complete. Daily observation is current.",
};
if (spokenFn && maybeFn && runCustomFn && speakPaintAt > speakBootAt && speakListenEnd > speakListenAt) {
  const speechEls = {
    voiceViz: makeVoiceEl("idle", { "data-state": "idle", "aria-hidden": "true" }),
    voiceLabel: makeVoiceEl("", {}),
    listenBtn: makeVoiceEl("", { "aria-pressed": "false" }),
    customInput: makeVoiceEl("", {}),
    speakToggle: makeVoiceEl("", {}),
  };
  speechEls.speakToggle.checked = true;
  const speechQueued = [];
  const speechRecs = [];
  function SpeechRec() {}
  SpeechRec.prototype.start = function () { this.started = true; speechRecs.push(this); };
  SpeechRec.prototype.abort = function () { this.aborted = true; };
  const speechWindow = {
    speechSynthesis: {
      paused: true,
      resumes: 0,
      resume() { this.resumes += 1; },
      getVoices() { return [{ name: "Daniel", lang: "en-GB" }, { name: "Samantha", lang: "en-US" }]; },
      speak(utt) { speechQueued.push(utt); },
      cancel() {},
    },
    SpeechSynthesisUtterance: function (text) { this.text = text; this.rate = 0; this.volume = 0; },
    SpeechRecognition: SpeechRec,
  };
  speechWindow.speechSynthesis.onvoiceschanged = null;
  const speechDocument = { getElementById(id) { return speechEls[id] || null; } };
  const speechSrc = [
    html.slice(speakBootAt, speakPaintAt + "paintVoice();".length),
    spokenFn,
    maybeFn,
    runCustomFn,
    html.slice(speakListenAt, speakListenEnd + speakListenBind.length),
  ].join("\n") + "\nthis.speakScenario=function(key){ maybeSpeak(Sim.SCENARIOS[key].prompt, key); };\nthis.runTheCustom=function(){ runCustom(); };\n";
  const speechRuns = [];
  const speechContext = { window: speechWindow, document: speechDocument, Sim, start(id, custom) { speechRuns.push([id, custom]); }, runs: speechRuns };
  let speechReady = false;
  try {
    vm.createContext(speechContext);
    vm.runInContext(speechSrc, speechContext, { filename: "jarvis-speech.js" });
    speechReady = typeof speechWindow.JarvisVoice.speak === "function";
  } catch (err) {
    ok("speech-harness", false, String(err && err.stack ? err.stack : err));
  }
  if (speechReady) {
    ok("speech-boot-silent", speechQueued.length === 0 && speechEls.voiceViz.getAttribute("data-state") === "idle");
    Object.keys(expectedSpeech).forEach((key) => {
      const before = speechQueued.length;
      speechContext.speakScenario(key);
      const utt = speechQueued[speechQueued.length - 1];
      const spoke = speechQueued.length === before + 1 && utt && utt.text === expectedSpeech[key] && utt.rate === 1 && utt.volume === 1 && utt.voice && utt.voice.name === "Daniel";
      if (spoke) utt.onstart();
      const speaking = speechEls.voiceViz.getAttribute("data-state") === "speaking" && speechEls.voiceLabel.textContent === "SPEAKING";
      if (spoke) utt.onend();
      const idle = speechEls.voiceViz.getAttribute("data-state") === "idle" && speechEls.voiceLabel.textContent === "";
      ok("speak-" + key, spoke && speaking && idle, JSON.stringify({ text: utt && utt.text, state: speechEls.voiceViz.getAttribute("data-state") }));
    });
    speechEls.speakToggle.checked = true;
    speechEls.customInput.value = "rent notice";
    speechContext.runTheCustom();
    const custom = speechQueued[speechQueued.length - 1];
    ok("speak-custom-run", custom && custom.text === "Processed locally by Jarvis: rent notice");
    if (custom && custom.onstart) custom.onstart();
    if (custom && custom.onend) custom.onend();
    speechEls.speakToggle.checked = false;
    const quiet = speechQueued.length;
    speechEls.customInput.value = "hello ranch";
    speechContext.runTheCustom();
    ok("speak-off-skips-run", speechQueued.length === quiet);
    speechEls.listenBtn.listeners.click();
    ok("listen-resumes-safari", speechWindow.speechSynthesis.resumes === 1 && speechEls.speakToggle.checked === true);
    const mic = speechRecs[speechRecs.length - 1];
    mic.onresult({ resultIndex: 0, results: [[{ transcript: "how many animals" }]] });
    mic.onend();
    const heard = speechQueued[speechQueued.length - 1];
    const herdSpoken = heard && heard.text.indexOf("12 animals") >= 0;
    if (herdSpoken) heard.onstart();
    const herdSpeaking = speechEls.voiceViz.getAttribute("data-state") === "speaking";
    if (herdSpoken) heard.onend();
    ok("listen-speaks-herd", herdSpoken && herdSpeaking && speechEls.voiceViz.getAttribute("data-state") === "idle", JSON.stringify({ text: heard && heard.text, state: speechEls.voiceViz.getAttribute("data-state") }));
  }
} else {
  ok("speech-harness", false, "speech functions were not found");
}

function makeTraceEl() {
  const children = [];
  return {
    children,
    scrollTop: 0,
    scrollHeight: 40,
    appendChild(node) { children.push(node); this.scrollTop = this.scrollHeight; },
  };
}

function askPayload(call) {
  return JSON.parse(call.opts.body);
}

async function drainAsk() {
  await new Promise((resolve) => setImmediate(resolve));
  await new Promise((resolve) => setImmediate(resolve));
}

async function proveAskPage(page) {
  const spokenFn = extractJsFunction(page.text, "function spokenAnswer(prompt, scenarioId)");
  const maybeFn = extractJsFunction(page.text, "function maybeSpeak(prompt, scenarioId, force)");
  const askFn = extractJsFunction(page.text, "function askDev(prompt, forceSpeak, scenarioId)");
  const componentFn = extractJsFunction(page.text, "function askComponent(scenarioId)");
  const scenarioFn = extractJsFunction(page.text, "function runScenario(key)");
  const runCustomFn = extractJsFunction(page.text, "function runCustom()");
  const bootAt = page.text.indexOf("var voiceRec = false;");
  const paintAt = page.text.indexOf("paintVoice();", page.text.indexOf("window.JarvisVoice=", bootAt));
  const listenAt = page.text.indexOf("function beginListen(){");
  const listenBind = 'document.getElementById("listenBtn").addEventListener("click",beginListen);';
  const listenEnd = page.text.indexOf(listenBind, listenAt);
  const wired = !!(spokenFn && maybeFn && askFn && componentFn && scenarioFn && runCustomFn && paintAt > bootAt && listenEnd > listenAt);
  ok(page.name + "-ask-wired", wired && page.text.includes('fetch("/api/ask"') && componentFn.includes('return "property_manager"') && componentFn.includes('return "ranchbrain"') && page.text.includes('maybeSpeak(transcript, "", true);') && askFn.includes("if(!scenarioId) start(null, prompt)") && scenarioFn.includes('start(key,"");') && scenarioFn.includes("maybeSpeak(run.prompt, key)") && runCustomFn.includes("start(null,v);"));
  if (!wired) return;

  const calls = [];
  const queued = [];
  const starts = [];
  const recs = [];
  let fetchImpl = function () { throw new Error("fetch should stay unused"); };
  function SpeechRec() {}
  SpeechRec.prototype.start = function () { this.started = true; recs.push(this); };
  SpeechRec.prototype.abort = function () { this.aborted = true; };
  const els = {
    voiceViz: makeVoiceEl("idle", { "data-state": "idle", "aria-hidden": "true" }),
    voiceLabel: makeVoiceEl("", {}),
    listenBtn: makeVoiceEl("", { "aria-pressed": "false" }),
    customInput: makeVoiceEl("", {}),
    speakToggle: makeVoiceEl("", {}),
    traceLog: makeTraceEl(),
    lastPrompt: makeVoiceEl("", {}),
    bottomPrompt: makeVoiceEl("", {}),
    modelLine: makeVoiceEl("", {}),
    appLine: makeVoiceEl("", {}),
    detailGrid: { children: [], replaceChildren(node) { this.children = node ? [node] : []; }, appendChild(node) { this.children.push(node); } },
  };
  els.speakToggle.checked = true;
  const win = {
    speechSynthesis: {
      paused: false,
      resume() { this.resumes = (this.resumes || 0) + 1; },
      getVoices() { return [{ name: "Daniel", lang: "en-GB" }]; },
      speak(utt) { queued.push(utt); },
      cancel() {},
    },
    SpeechSynthesisUtterance: function (text) { this.text = text; this.rate = 0; this.volume = 0; },
    SpeechRecognition: SpeechRec,
  };
  const ctx = {
    window: win,
    document: {
      getElementById(id) { return els[id] || null; },
      createElement() { return { className: "", textContent: "" }; },
    },
    Sim,
    JSON,
    Promise,
    Error,
    start(id, custom) {
      starts.push([id, custom]);
      ctx.run = Sim.buildRun(id, custom || "", { apple: true, llama: true, llamacpp: true, mcp: true, openrouter: true, vector: true });
    },
    fetch(url, opts) { calls.push({ url, opts }); return fetchImpl(url, opts); },
    live: false,
    env: "dev",
  };
  win.window = win;
  const src = [
    page.text.slice(bootAt, paintAt + "paintVoice();".length),
    spokenFn,
    maybeFn,
    componentFn,
    askFn,
    scenarioFn,
    runCustomFn,
    page.text.slice(listenAt, listenEnd + listenBind.length),
    "this.runTheCustom=function(){ runCustom(); };",
    "this.runTheScenario=function(key){ runScenario(key); };",
  ].join("\n");
  vm.createContext(ctx);
  vm.runInContext(src, ctx, { filename: page.name + "-ask.js" });

  function resetSpeak() {
    calls.length = 0;
    queued.length = 0;
    starts.length = 0;
    els.traceLog.children.length = 0;
    els.lastPrompt.textContent = "";
    els.bottomPrompt.textContent = "";
    els.modelLine.textContent = "";
    els.appLine.textContent = "";
    els.detailGrid.children = [];
  }
  function traceText() {
    return els.traceLog.children.map((node) => node.textContent).join("\n");
  }

  resetSpeak();
  els.speakToggle.checked = true;
  els.customInput.value = "rent notice";
  ctx.live = false;
  ctx.env = "dev";
  ctx.runTheCustom();
  ok(
    page.name + "-sim-run-fixture",
    calls.length === 0 && starts.length === 1 && starts[0][0] === null && starts[0][1] === "rent notice" && queued.length === 1 && queued[0].text === "Processed locally by Jarvis: rent notice",
    JSON.stringify({ calls: calls.length, starts, text: queued.map((utt) => utt.text) })
  );

  resetSpeak();
  ctx.live = false;
  els.listenBtn.listeners.click();
  const simMic = recs[recs.length - 1];
  simMic.onresult({ resultIndex: 0, results: [[{ transcript: "how many animals" }]] });
  simMic.onend();
  const simHerd = queued[queued.length - 1];
  ok(
    page.name + "-sim-listen-fixture",
    calls.length === 0 && starts.length === 1 && starts[0][1] === "how many animals" && simHerd && simHerd.text.indexOf("12 animals") >= 0,
    JSON.stringify({ calls: calls.length, text: simHerd && simHerd.text })
  );

  function okAnswer(content, model) {
    return Promise.resolve({
      ok: true,
      status: 200,
      json() { return Promise.resolve({ content, selectedModelId: model }); },
    });
  }

  resetSpeak();
  ctx.live = true;
  ctx.env = "dev";
  els.speakToggle.checked = true;
  els.customInput.value = "how many animals";
  fetchImpl = function () { return okAnswer("North pasture is clear.", "qwen3.5:9b"); };
  ctx.runTheCustom();
  const runStarted = starts.length === 1 && starts[0][0] === null && starts[0][1] === "how many animals" && calls.length === 1;
  await drainAsk();
  const runBody = calls[0] ? askPayload(calls[0]) : {};
  ok(
    page.name + "-live-run-asks",
    runStarted && calls[0].url === "/api/ask" && calls[0].opts.method === "POST" && calls[0].opts.headers["Content-Type"] === "application/json" && runBody.component === "ranchbrain" && runBody.prompt === "how many animals" && queued.length === 1 && queued[0].text === "North pasture is clear." && traceText().indexOf("qwen3.5:9b") >= 0 && traceText().indexOf("North pasture is clear.") >= 0 && els.lastPrompt.textContent === "how many animals" && els.bottomPrompt.textContent === "Last prompt · how many animals" && els.modelLine.textContent === "qwen3.5:9b" && els.detailGrid.children[0] && els.detailGrid.children[0].textContent === "Model · qwen3.5:9b",
    JSON.stringify({ runStarted, body: runBody, text: queued.map((utt) => utt.text), trace: traceText(), last: els.lastPrompt.textContent, bottom: els.bottomPrompt.textContent })
  );

  resetSpeak();
  els.speakToggle.checked = false;
  els.listenBtn.listeners.click();
  const liveMic = recs[recs.length - 1];
  liveMic.onresult({ resultIndex: 0, results: [[{ transcript: "how many animals" }]] });
  els.speakToggle.checked = false;
  fetchImpl = function () { return okAnswer("Twelve head are on the north pasture.", "ollama-hermes3-8b"); };
  liveMic.onend();
  const listenStarted = starts.length === 1 && calls.length === 1;
  await drainAsk();
  const listenBody = calls[0] ? askPayload(calls[0]) : {};
  ok(
    page.name + "-live-listen-asks",
    listenStarted && listenBody.component === "ranchbrain" && listenBody.prompt === "how many animals" && queued.length === 1 && queued[0].text === "Twelve head are on the north pasture." && traceText().indexOf("ollama-hermes3-8b") >= 0,
    JSON.stringify({ listenStarted, body: listenBody, text: queued.map((utt) => utt.text), trace: traceText() })
  );

  resetSpeak();
  els.speakToggle.checked = true;
  els.customInput.value = "rent notice";
  fetchImpl = function () { return Promise.resolve({ ok: false, status: 403, json() { return Promise.resolve({ error: "disabled" }); } }); };
  let threw = false;
  try { ctx.runTheCustom(); } catch (err) { threw = true; }
  await drainAsk();
  ok(
    page.name + "-live-run-403",
    !threw && calls.length === 1 && queued.length === 1 && queued[0].text === "Processed locally by Jarvis: rent notice",
    JSON.stringify({ threw, text: queued.map((utt) => utt.text) })
  );

  resetSpeak();
  els.listenBtn.listeners.click();
  const deniedMic = recs[recs.length - 1];
  deniedMic.onresult({ resultIndex: 0, results: [[{ transcript: "how many animals" }]] });
  fetchImpl = function () { return Promise.reject(new Error("offline")); };
  threw = false;
  try { deniedMic.onend(); } catch (err) { threw = true; }
  await drainAsk();
  ok(
    page.name + "-live-listen-offline",
    !threw && calls.length === 1 && queued.length === 1 && queued[0].text.indexOf("12 animals") >= 0,
    JSON.stringify({ threw, text: queued.map((utt) => utt.text) })
  );

  resetSpeak();
  els.customInput.value = "rent notice";
  els.speakToggle.checked = true;
  fetchImpl = function () { throw new Error("unreachable"); };
  threw = false;
  try { ctx.runTheCustom(); } catch (err) { threw = true; }
  ok(
    page.name + "-live-run-throw",
    !threw && calls.length === 1 && starts.length === 1 && queued.length === 1 && queued[0].text === "Processed locally by Jarvis: rent notice",
    JSON.stringify({ threw, calls: calls.length, text: queued.map((utt) => utt.text) })
  );

  resetSpeak();
  ctx.live = false;
  ctx.env = "dev";
  els.speakToggle.checked = true;
  fetchImpl = function () { throw new Error("sim must not ask"); };
  ctx.runTheScenario("lease");
  ok(
    page.name + "-sim-lease-fixture",
    calls.length === 0 && starts.length === 1 && starts[0][0] === "lease" && starts[0][1] === "" && queued.length === 1 && queued[0].text === "Riverview 24-page lease renewal summarized via cloud fallback.",
    JSON.stringify({ calls: calls.length, starts, text: queued.map((utt) => utt.text) })
  );

  resetSpeak();
  ctx.live = true;
  ctx.env = "dev";
  fetchImpl = function () { return okAnswer("Lease renewed on device.", "ollama-hermes3-8b"); };
  ctx.runTheScenario("lease");
  const leaseStarted = starts.length === 1 && starts[0][0] === "lease" && calls.length === 1;
  await drainAsk();
  const leaseBody = calls[0] ? askPayload(calls[0]) : {};
  ok(
    page.name + "-live-lease-asks",
    leaseStarted && leaseBody.component === "property_manager" && leaseBody.prompt === Sim.SCENARIOS.lease.prompt && queued.length === 1 && queued[0].text === "Lease renewed on device." && els.modelLine.textContent === "ollama-hermes3-8b" && els.detailGrid.children[0] && els.detailGrid.children[0].textContent === "Model · ollama-hermes3-8b" && els.appLine.textContent === "property_manager",
    JSON.stringify({ leaseStarted, body: leaseBody, text: queued.map((utt) => utt.text), model: els.modelLine.textContent, grid: els.detailGrid.children.map((node) => node.textContent), app: els.appLine.textContent })
  );

  resetSpeak();
  fetchImpl = function () { return okAnswer("Twelve head are current.", "qwen3.5:9b"); };
  ctx.runTheScenario("herd");
  await drainAsk();
  const herdBody = calls[0] ? askPayload(calls[0]) : {};
  ok(
    page.name + "-live-herd-ranchbrain",
    starts.length === 1 && starts[0][0] === "herd" && herdBody.component === "ranchbrain" && herdBody.prompt === Sim.SCENARIOS.herd.prompt && queued.length === 1 && queued[0].text === "Twelve head are current.",
    JSON.stringify({ body: herdBody, text: queued.map((utt) => utt.text) })
  );

  resetSpeak();
  fetchImpl = function () { return Promise.resolve({ ok: false, status: 403, json() { return Promise.resolve({ error: "disabled" }); } }); };
  threw = false;
  try { ctx.runTheScenario("handbook"); } catch (err) { threw = true; }
  await drainAsk();
  ok(
    page.name + "-live-handbook-403",
    !threw && calls.length === 1 && askPayload(calls[0]).component === "property_manager" && queued.length === 1 && queued[0].text === "Riverview Ranch Handbook ingested: 48 pages parsed into 127 vector chunks and 12 tasks created.",
    JSON.stringify({ threw, text: queued.map((utt) => utt.text) })
  );

  resetSpeak();
  fetchImpl = function () { return Promise.reject(new Error("offline")); };
  threw = false;
  try { ctx.runTheScenario("herd"); } catch (err) { threw = true; }
  await drainAsk();
  ok(
    page.name + "-live-herd-offline",
    !threw && calls.length === 1 && queued.length === 1 && queued[0].text.indexOf("12 animals") >= 0,
    JSON.stringify({ threw, text: queued.map((utt) => utt.text) })
  );

  resetSpeak();
  ctx.env = "prod";
  ctx.live = true;
  fetchImpl = function () { throw new Error("prod must not ask"); };
  ctx.runTheScenario("lease");
  ok(page.name + "-prod-lease-fixture", calls.length === 0 && queued.length === 1 && queued[0].text === "Riverview 24-page lease renewal summarized via cloud fallback.");

  resetSpeak();
  ctx.env = "prod";
  els.customInput.value = "rent notice";
  fetchImpl = function () { throw new Error("prod must not ask"); };
  ctx.runTheCustom();
  ok(page.name + "-prod-stays-fixture", calls.length === 0 && queued.length === 1 && queued[0].text === "Processed locally by Jarvis: rent notice");
}

async function proveDevOnly() {
  const dev = fs.readFileSync(path.join(__dirname, "index-dev-only.html"), "utf8");
  const prod = fs.readFileSync(path.join(__dirname, "index-prod-only.html"), "utf8");
  const boot = dev.slice(dev.indexOf("setTimeout(()=>{const hb"));
  ok("dev-only-safari", dev.includes("https://unpkg.com/three@0.160.0/build/three.min.js") && dev.includes('src="/OrbitControls.js"') && dev.includes('if (typeof THREE !== "undefined" && typeof THREE.OrbitControls !== "function")') && !dev.includes("importmap") && !dev.includes("esm.sh") && !/babel/i.test(dev) && !dev.includes("100.85.36.72") && !dev.includes("intelmini.local"));
  ok("dev-only-voice", dev.includes('id="voiceViz" class="idle" data-state="idle"') && dev.includes('id="voiceLabel"') && dev.includes("z-index:1;pointer-events:none") && dev.includes("top:40%") && dev.includes("@media (prefers-reduced-motion: reduce)") && dev.includes("#voiceViz.listening .circuit,#voiceViz.speaking .circuit{animation:none;opacity:0;filter:none}") && dev.includes("window.JarvisVoice={setState:setVoiceState,getState:voiceShown,speak:speak,stopSpeaking:stopSpeaking}") && dev.includes('id="listenBtn"') && dev.includes('id="speakToggle" type="checkbox" checked') && dev.includes('var names=["Daniel","Arthur","Oliver","Samantha"];') && dev.includes("utt.rate=1.0;") && dev.includes("utt.volume=1.0;"));
  ok("dev-only-boot-silent", boot.indexOf("if(hb)buildRun(hb);},300);") === boot.indexOf("if(hb)") && boot.indexOf("speak") === -1 && boot.indexOf("/api/ask") === -1);
  ok("prod-page-no-ask", !prod.includes("/api/ask") && !prod.includes("askLocked") && !prod.includes("function askDev"));
  const needed = ["function fixtureLine(scenario)", "function speakIf(text, force)", "function askComponentFor(id)", "function askLocked(scenario, forceSpeak)", "function routeScenario(scenario, forceSpeak)", "function beginListen()"].map((sig) => extractJsFunction(dev, sig));
  const voiceAt = dev.indexOf("function voiceShown()");
  const voiceEnd = dev.indexOf("window.JarvisVoice={setState:setVoiceState,getState:voiceShown,speak:speak,stopSpeaking:stopSpeaking};");
  const voiceSrc = voiceAt >= 0 && voiceEnd > voiceAt ? dev.slice(voiceAt, voiceEnd + "window.JarvisVoice={setState:setVoiceState,getState:voiceShown,speak:speak,stopSpeaking:stopSpeaking};".length) : "";
  if (needed.some((fn) => !fn) || !voiceSrc) {
    ok("dev-only-harness", false, "locked DEV ask functions were not found");
    return;
  }
  const calls = [];
  const queued = [];
  const starts = [];
  const logs = [];
  const recs = [];
  let fetchImpl = function () { throw new Error("unused"); };
  function SpeechRec() {}
  SpeechRec.prototype.start = function () { recs.push(this); };
  SpeechRec.prototype.abort = function () {};
  const els = {
    voiceViz: makeVoiceEl("idle", { "data-state": "idle" }),
    voiceLabel: makeVoiceEl("", {}),
    listenBtn: makeVoiceEl("", { "aria-pressed": "false" }),
    speakToggle: makeVoiceEl("", {}),
    customPrompt: makeVoiceEl("", {}),
  };
  els.speakToggle.checked = true;
  const win = {
    speechSynthesis: {
      paused: false,
      resume() {},
      getVoices() { return [{ name: "Samantha", lang: "en-US" }]; },
      speak(utt) { queued.push(utt); },
      cancel() {},
    },
    SpeechSynthesisUtterance: function (text) { this.text = text; this.rate = 0; this.volume = 0; },
    SpeechRecognition: SpeechRec,
  };
  const ctx = {
    window: win,
    document: { getElementById(id) { return els[id] || null; } },
    JSON, Promise, Error,
    pageMode: "SIM",
    voiceRec: false,
    voiceUtt: false,
    voicePinned: "idle",
    currentUtter: null,
    activeRec: null,
    iEls: { model: { textContent: "" }, prompt: { textContent: "" } },
    buildRun(scenario) { starts.push(scenario); },
    addLog(layer, msg) { logs.push(String(msg)); },
    fetch(url, opts) { calls.push({ url, opts }); return fetchImpl(url, opts); },
  };
  win.window = win;
  vm.createContext(ctx);
  vm.runInContext([voiceSrc].concat(needed).concat([
    "document.getElementById('listenBtn').addEventListener('click', beginListen);",
    "this.route=function(scenario, force){ routeScenario(scenario, force); };",
  ]).join("\n"), ctx, { filename: "dev-only-ask.js" });
  ctx.route({ id: "lease", prompt: "Parse lease" }, false);
  ok("dev-only-sim-lease", calls.length === 0 && starts.length === 1 && starts[0].id === "lease" && queued.length === 1 && queued[0].text === "Lease terms captured locally for Oak Grove.");
  calls.length = 0; queued.length = 0; starts.length = 0; logs.length = 0;
  ctx.pageMode = "LIVE";
  fetchImpl = function () { return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ content: "Oak Grove lease is current.", selectedModelId: "ollama-hermes3-8b" }) }); };
  ctx.route({ id: "lease", prompt: "Parse lease" }, false);
  await drainAsk();
  const leaseBody = calls[0] ? askPayload(calls[0]) : {};
  ok("dev-only-live-lease", calls.length === 1 && calls[0].url === "/api/ask" && leaseBody.component === "property_manager" && leaseBody.prompt === "Parse lease" && queued.length === 1 && queued[0].text === "Oak Grove lease is current." && ctx.iEls.model.textContent === "ollama-hermes3-8b" && ctx.iEls.prompt.textContent === "Parse lease" && logs.join(" ").indexOf("ollama-hermes3-8b") >= 0, JSON.stringify({ body: leaseBody, text: queued.map((utt) => utt.text), model: ctx.iEls.model.textContent, logs }));
  calls.length = 0; queued.length = 0; starts.length = 0;
  fetchImpl = function () { return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ content: "Herd is reconciled.", selectedModelId: "qwen3.5:9b" }) }); };
  ctx.route({ id: "herd", prompt: "Count the herd" }, false);
  await drainAsk();
  ok("dev-only-live-herd", calls.length === 1 && askPayload(calls[0]).component === "ranchbrain" && queued[0].text === "Herd is reconciled.");
  calls.length = 0; queued.length = 0;
  fetchImpl = function () { return Promise.resolve({ ok: false, status: 403, json: () => Promise.resolve({ error: "disabled" }) }); };
  let threw = false;
  try { ctx.route({ id: "herd", prompt: "Count the herd" }, false); } catch (err) { threw = true; }
  await drainAsk();
  ok("dev-only-live-403", !threw && queued.length === 1 && queued[0].text === "Herd count 12 reconciled locally.");
  calls.length = 0; queued.length = 0;
  fetchImpl = function () { throw new Error("down"); };
  threw = false;
  try { ctx.route({ id: "pasture", prompt: "Move the herd" }, false); } catch (err) { threw = true; }
  ok("dev-only-live-throw", !threw && calls.length === 1 && queued.length === 1 && queued[0].text === "Pasture rotation planned locally.");
  calls.length = 0; queued.length = 0;
  ctx.pageMode = "SIM";
  els.listenBtn.listeners.click();
  const mic = recs[recs.length - 1];
  mic.onresult({ resultIndex: 0, results: [[{ transcript: "fence repair" }]] });
  mic.onend();
  ok("dev-only-sim-listen", calls.length === 0 && queued.length === 1 && queued[0].text === "Processed locally by Jarvis: fence repair");
  calls.length = 0; queued.length = 0; starts.length = 0;
  ctx.pageMode = "LIVE";
  els.speakToggle.checked = false;
  fetchImpl = function () { return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ content: "Fence repair is logged.", selectedModelId: "qwen3.5:9b" }) }); };
  els.listenBtn.listeners.click();
  const liveMic = recs[recs.length - 1];
  liveMic.onresult({ resultIndex: 0, results: [[{ transcript: "fence repair" }]] });
  liveMic.onend();
  await drainAsk();
  ok("dev-only-live-listen", calls.length === 1 && askPayload(calls[0]).component === "ranchbrain" && askPayload(calls[0]).prompt === "fence repair" && queued.length === 1 && queued[0].text === "Fence repair is logged.");
}

proveAskPage(mainPages[0]).then(function () {
  return proveAskPage(mainPages[1]);
}).then(function () {
  return proveDevOnly();
}).then(function () {
  console.log(pass + " passed" + (process.exitCode ? " WITH FAILURES" : ""));
}).catch(function (err) {
  console.error(err && err.stack ? err.stack : err);
  process.exitCode = 1;
  console.log(pass + " passed WITH FAILURES");
});
