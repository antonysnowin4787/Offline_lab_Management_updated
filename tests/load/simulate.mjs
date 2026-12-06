// Simulated browsers for the load test. Started by run_load_test.py; do not run alone.
// Reads its settings as JSON from argv[2] and prints one JSON line of results at the end.
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(path.join(here, "..", "..", "static", "lib", "package.json"));
const { io } = require("socket.io-client");

const cfg = JSON.parse(process.argv[2]);
const BASE = cfg.base;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const rand = (a, b) => a + Math.random() * (b - a);

const stats = {
  login_ms: [], page_ms: [], connect_ms: [], echo_ms: [], run_ms: [], teacher_lag_ms: [],
  teacher_events: 0, teacher_bytes: 0, teacher_max_bytes: 0,
  keystrokes: 0, snapshots: 0, runs: 0, runs_wrong: 0, violations: 0,
  errors: [], disconnects: 0,
};
const err = (what) => { if (stats.errors.length < 50) stats.errors.push(String(what).slice(0, 200)); };

async function login(url, form) {
  const t0 = performance.now();
  const r = await fetch(BASE + url, {
    method: "POST", redirect: "manual",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams(form),
  });
  const cookie = r.headers.getSetCookie().map((c) => c.split(";")[0]).join("; ");
  stats.login_ms.push(performance.now() - t0);
  return { cookie, location: r.headers.get("location") || "" };
}

function connect(cookie) {
  return new Promise((resolve, reject) => {
    const t0 = performance.now();
    const s = io(BASE, { transports: ["websocket"], extraHeaders: { Cookie: cookie }, reconnection: true });
    const timer = setTimeout(() => reject(new Error("socket connect timeout")), 20000);
    s.once("connect", () => { clearTimeout(timer); stats.connect_ms.push(performance.now() - t0); resolve(s); });
    s.on("disconnect", (reason) => { if (!stopping) { stats.disconnects++; err("disconnect: " + reason); } });
  });
}

let stopping = false;
const lastTyped = new Map();   // student_id -> {stamp, sentAt}

async function teacher(t) {
  const { cookie, location } = await login("/login/teacher",
    { username: t.username, password: cfg.password, classroom_code: t.code });
  if (!location.endsWith("/teacher")) throw new Error("teacher login failed: " + t.username);
  const s = await connect(cookie);
  s.on("teacher_state", (payload) => {
    const size = JSON.stringify(payload).length;
    stats.teacher_events++; stats.teacher_bytes += size;
    stats.teacher_max_bytes = Math.max(stats.teacher_max_bytes, size);
    const now = Date.now();
    for (const [sid, st] of Object.entries(payload.students || {})) {
      const m = /# t=(\d+)/.exec(st.code || "");
      const typed = lastTyped.get(sid);
      if (m && typed && Number(m[1]) === typed.stamp && !typed.seen) {
        typed.seen = true;
        stats.teacher_lag_ms.push(now - typed.sentAt);
      }
    }
  });
  s.emit("register_teacher");
  return s;
}

const PROGRAM = (n) => `# t=${Date.now()}\nn = int(input())\ntotal = 0\nfor i in range(n):\n    total += i * i\nprint(total)\n`;

async function student(st) {
  const { cookie, location } = await login("/login/student",
    { student_id: st.id, password: cfg.password, classroom_code: st.code });
  if (!location.includes("/student/portal")) throw new Error("student login failed: " + st.id + " -> " + location);
  const t0 = performance.now();
  const page = await fetch(BASE + "/student/workspace", { headers: { Cookie: cookie }, redirect: "manual" });
  stats.page_ms.push(performance.now() - t0);
  if (page.status !== 200) err(`workspace ${st.id}: ${page.status}`);
  await page.arrayBuffer();

  const s = await connect(cookie);
  const pending = [];                      // send times of code_updates awaiting their student_state
  s.on("student_state", () => { const t = pending.shift(); if (t) stats.echo_ms.push(performance.now() - t); });
  s.on("server_error", (e) => err("server_error " + JSON.stringify(e)));
  s.emit("register_student", { language: "python" });

  let code = "";
  const program = PROGRAM();
  const send = (snapshot) => {
    pending.push(performance.now());
    s.emit("code_update", { code, language: "python", snapshot, reason: snapshot ? "autosave" : "typing", status: "active" });
  };
  let nextRun = Date.now() + rand(10, cfg.runEverySec) * 1000;
  while (!stopping) {
    // a burst of typing, like a student writing a few lines
    const burst = Math.round(rand(20, 80));
    for (let i = 0; i < burst && !stopping; i++) {
      if (code.length >= program.length + 2000) code = "";
      const stamp = Date.now();
      code = `# t=${stamp}\n` + (code.replace(/^# t=\d+\n/, "") + "x").slice(-2000);
      lastTyped.set(st.id, { stamp, sentAt: stamp, seen: false });
      send(false);
      stats.keystrokes++;
      await sleep(1000 / cfg.keysPerSec * rand(0.5, 1.5));
    }
    await sleep(4000);                      // the page saves a snapshot after 4 s without typing
    if (stopping) break;
    send(true); stats.snapshots++;
    if (Math.random() < cfg.violationChance) {
      s.emit("status_update", { status: "tab_switched" }); stats.violations++;
      pending.push(performance.now());
    }
    if (Date.now() >= nextRun) {
      nextRun = Date.now() + rand(0.7, 1.3) * cfg.runEverySec * 1000;
      const r0 = performance.now();
      try {
        const r = await fetch(BASE + "/run", {
          method: "POST", headers: { "Content-Type": "application/json", Cookie: cookie },
          body: JSON.stringify({ student_id: st.id, language: "python", code: PROGRAM(), stdin: "1000\n" }),
        });
        const body = await r.json();
        stats.run_ms.push(performance.now() - r0); stats.runs++;
        if (!String(body.stdout || body.output || "").includes("332833500")) {
          stats.runs_wrong++; err(`run ${st.id}: ${r.status} ${JSON.stringify(body).slice(0, 150)}`);
        }
      } catch (e) { err("run " + e); }
    }
    await sleep(rand(2000, 8000));         // thinking
  }
  s.disconnect();
  await fetch(BASE + "/logout", { headers: { Cookie: cookie }, redirect: "manual" });
}

const sockets = [];
const started = Date.now();
const teachers = await Promise.all(cfg.teachers.map((t) => teacher(t).catch((e) => { err(e); return null; })));
sockets.push(...teachers.filter(Boolean));
// everyone logs in within the first few seconds, as at the start of a lab
const tasks = cfg.students.map(async (st, i) => {
  await sleep((i / cfg.students.length) * cfg.loginSpreadSec * 1000);
  try { await student(st); } catch (e) { err(e); }
});
await sleep(cfg.durationSec * 1000);
stopping = true;
await Promise.race([Promise.all(tasks), sleep(30000)]);
for (const s of sockets) s.disconnect();

const pct = (arr, p) => { if (!arr.length) return null; const a = [...arr].sort((x, y) => x - y);
  return Math.round(a[Math.min(a.length - 1, Math.floor(p / 100 * a.length))]); };
const sum = (arr) => ({ n: arr.length, p50: pct(arr, 50), p95: pct(arr, 95), max: pct(arr, 100) });
console.log(JSON.stringify({
  seconds: Math.round((Date.now() - started) / 1000),
  login_ms: sum(stats.login_ms), page_ms: sum(stats.page_ms), connect_ms: sum(stats.connect_ms),
  keystroke_echo_ms: sum(stats.echo_ms), teacher_sees_typing_ms: sum(stats.teacher_lag_ms), run_ms: sum(stats.run_ms),
  keystrokes: stats.keystrokes, snapshots: stats.snapshots, violations: stats.violations,
  runs: stats.runs, runs_wrong: stats.runs_wrong,
  teacher_events: stats.teacher_events, teacher_avg_kb: stats.teacher_events ? Math.round(stats.teacher_bytes / stats.teacher_events / 1024) : 0,
  teacher_max_kb: Math.round(stats.teacher_max_bytes / 1024),
  disconnects: stats.disconnects, errors: stats.errors,
}));
process.exit(0);
