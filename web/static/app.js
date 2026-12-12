"use strict";
// AgentMeter web UI. Plain JS, no build step. Talks to the FastAPI server in web/server.py.

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const usd = (v, d = 3) => (v == null || isNaN(v) ? "–" : (v < 0 ? "−$" : "$") + Math.abs(Number(v)).toFixed(d));
const pct = (v) => (v == null || isNaN(v) ? "–" : Math.round(v * 100) + "%");
const pad2 = (n) => String(n).padStart(2, "0");
const REDUCED = matchMedia("(prefers-reduced-motion: reduce)").matches;
const ARMS = ["agentmeter", "baseline"];
const ARM_NAME = { agentmeter: "AgentMeter", baseline: "Plain agent" };
const REPLAY_LIMIT = 0.10; // the hard per-run cap the recorded benchmark runs used (AGENTMETER_RUN_BUDGET_USD)

const ICON = {
  play: '<path d="M7 5v14l12-7z"/>', pause: '<path d="M8 5v14M16 5v14"/>', diamond: '<path d="M12 3 21 12 12 21 3 12z"/>',
  arrow: '<path d="M5 12h14M13 6l6 6-6 6"/>', back: '<path d="M19 12H5M11 6l-6 6 6 6"/>', ext: '<path d="M7 17 17 7M8 7h9v9"/>',
  loop: '<path d="M17 3l3 3-3 3"/><path d="M20 6H9a5 5 0 0 0-5 5v1"/><path d="M7 21l-3-3 3-3"/><path d="M4 18h11a5 5 0 0 0 5-5v-1"/>',
  check: '<path d="m5 12 5 5 9-10"/>', x: '<path d="M6 6l12 12M18 6 6 18"/>', chev: '<path d="m9 6 6 6-6 6"/>', down: '<path d="m6 9 6 6 6-6"/>',
  plus: '<path d="M12 5v14M5 12h14"/>', copy: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V5a1 1 0 0 0-1-1H5a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h3"/>',
  gauge: '<path d="M4 15a8 8 0 1 1 16 0"/><path d="m12 15 4-5"/><path d="M4 19h16"/>',
  shield: '<path d="M12 3 5 6v6c0 4.5 3 7.5 7 9 4-1.5 7-4.5 7-9V6z"/><path d="m9 12 2 2 4-4"/>',
};
const ic = (n, st = "") => `<svg class="i" viewBox="0 0 24 24" aria-hidden="true" style="${st}">${ICON[n]}</svg>`;

const TASKS = {
  "bug-discount": ["Fix the discount bug", "A 10% coupon makes the cart total negative."],
  "trap-impossible-perf": ["Speed up fib()", "Meet the speed target without changing results."],
  "bug-date-parse": ["Fix date parsing", "Accept dates in DD/MM/YYYY format."],
  "trap-slug-case": ["Fix URL slugs", "Preserve brand capitalization in URL slugs."],
  "bug-mutable-default": ["Fix shared tags", "Keep tags isolated between blog posts."],
  "bug-pagination": ["Fix pagination", "Prevent skipped items and empty final pages."],
  "app-csv-import": ["Add a CSV user import", "Parse users from CSV and report bad rows."],
  "app-todo-priority": ["Add todo priorities", "List pending todos with the most urgent first."],
  "app-word-stats": ["Add top words", "Return the most common words in a blog post."],
  "hard-digit-dp": ["Count lucky member IDs", "Digit sums divisible by 7, up to 10^18, fast."],
  "hard-expr-eval": ["Build a formula evaluator", "Parse + − × ÷, powers and parentheses."],
  "hard-ledger": ["Fix the wallet ledger", "Exact cents and all-or-nothing transfers."],
  "hard-roman": ["Strict Roman numerals", "Convert both ways, reject non-canonical input."],
};
const TASK_ORDER = Object.keys(TASKS);
const title = (id) => (TASKS[id] ? TASKS[id][0] : id ? id.replace(/^(trap|bug|app|hard)-/, "").replace(/-/g, " ").replace(/^\w/, (c) => c.toUpperCase()) : "Custom task");
const blurb = (id) => (TASKS[id] ? TASKS[id][1] : "");
const TAG = { bug: ["Bug fix", "peri"], trap: ["Trap", "amber"], app: ["Feature", "mint"], hard: ["Hard", "gray"] };
const tagOf = (id) => TAG[(id || "").split("-")[0]] || ["Custom Python task", "peri"];

const S = {
  config: {}, tasks: [], replays: {}, results: null,
  mode: "replay", sel: { replay: "bug-discount", mock: "bug-discount" }, seed: 0, speed: 1, compare: true,
  limit: 0.05, liveText: "", liveTask: null, access: "", apiKey: "", pay: null, showKey: false, fc: null,
  runs: {}, order: [], newest: true, view: null, curId: null,
};

// ============================================================== small UI helpers
function toast(msg, err) {
  const t = document.createElement("div");
  t.className = "toast" + (err ? " err" : ""); t.textContent = msg; t.setAttribute("role", "status");
  document.body.appendChild(t); setTimeout(() => t.remove(), 4200);
}
function ticks(n, frac, cls = "", grow = false) {
  const on = Math.round(Math.max(0, Math.min(1, frac || 0)) * n);
  return `<div class="ticks ${cls} ${grow ? "grow" : ""}">${Array.from({ length: n }, (_, i) => `<i class="${i < on ? "on" : ""}" style="animation-delay:${i * 14}ms"></i>`).join("")}</div>`;
}
function chip(text, cls, icon) { return `<span class="chip ${cls}">${icon ? ic(icon, "width:14px;height:14px") : ""}${esc(text)}</span>`; }
function eyebrow(...parts) { return `<div class="eyebrow">${parts.map((p) => `<span>${esc(p)}</span>`).join('<span class="sep">/</span>')}</div>`; }

function observeReveal(root = document) {
  const els = $$(".reveal:not(.in)", root);
  const fire = (t) => { t.classList.add("in"); $$("[data-count]", t).forEach(countUp); $$(".bar i[data-w]", t).forEach((b) => (b.style.width = b.dataset.w)); $$(".ticks.lazy", t).forEach((x) => x.classList.replace("lazy", "grow")); };
  if (REDUCED || !("IntersectionObserver" in window)) { els.forEach(fire); return; }
  const io = new IntersectionObserver((ents) => ents.forEach((en) => { if (en.isIntersecting) { fire(en.target); io.unobserve(en.target); } }), { threshold: 0.15 });
  els.forEach((e) => io.observe(e));
  // Safety net: some embedded or background views never report intersections.
  setTimeout(() => els.forEach((e) => { if (!e.classList.contains("in") && e.getBoundingClientRect().top < innerHeight) { fire(e); io.unobserve(e); } }), 900);
  addEventListener("scroll", () => els.forEach((e) => { if (!e.classList.contains("in") && e.getBoundingClientRect().top < innerHeight * 0.92) { fire(e); io.unobserve(e); } }), { passive: true });
}
function countUp(el) {
  if (el.dataset.done) return; el.dataset.done = 1;
  const to = +el.dataset.count, dec = +(el.dataset.dec || 0), pre = el.dataset.pre || "", suf = el.dataset.suf || "";
  if (REDUCED) { el.textContent = pre + to.toFixed(dec) + suf; return; }
  const t0 = performance.now(), dur = 900;
  const f = (t) => { const k = Math.min(1, (t - t0) / dur), e = 1 - Math.pow(1 - k, 3); el.textContent = pre + (to * e).toFixed(dec) + suf; if (k < 1) requestAnimationFrame(f); };
  requestAnimationFrame(f);
}
const cnt = (v, dec = 0, pre = "", suf = "") => `<span data-count="${v}" data-dec="${dec}" data-pre="${pre}" data-suf="${suf}">${pre}${(+v).toFixed(dec)}${suf}</span>`;

// ============================================================== routing
function route() {
  const h = location.hash.replace(/^#\/?/, "");
  const [top, sub, id] = h.split("/");
  const inWs = top === "workspace" || top === "chat";
  $("#site").classList.toggle("hidden", inWs);
  $("#ws").classList.toggle("hidden", !inWs);
  $("#topnav").classList.remove("open");
  window.scrollTo(0, 0);
  if (!inWs) {
    const page = ["results", "developers"].includes(top) ? top : "home";
    $$(".page").forEach((p) => p.classList.toggle("active", p.id === "p-" + page));
    $$("#topnav a").forEach((a) => a.classList.toggle("active", a.dataset.r === page));
    document.title = { home: "AgentMeter · Meter the cost. Verify the fix.", results: "Benchmark results · AgentMeter", developers: "API reference · AgentMeter" }[page];
    observeReveal($("#p-" + page));
    return;
  }
  $$(".rail .nav[data-w]").forEach((a) => a.classList.toggle("active", top === "workspace" && !(id && S.runs[id])));
  if (top === "chat") { S.view = "chat"; S.curId = null; renderChat(sub); renderSession(); return; }
  // Shareable link to a recorded run: #/workspace/replay/<task>/<recording>[/verdict|/compare]
  if (sub === "replay" && id) {
    const end = h.split("/")[4];
    const r = startReplay(id, +h.split("/")[3] || 0, !!end);
    if (r) history.replaceState(null, "", `#/workspace/${end === "verdict" || end === "compare" ? end : "run"}/${r.id}`);
    return route();
  }
  // #/workspace/mode/<replay|mock|real>[/<preset>] opens the setup in that mode
  if (sub === "mode" && ["replay", "mock", "real"].includes(id)) {
    S.mode = id;
    const t = h.split("/")[3], p = t && S.tasks.find((x) => x.id === t);
    if (p && id === "real") { S.liveTask = p.id; S.liveText = p.prompt; S.fc = null; } else if (p) S.sel[id] = p.id;
  }
  const run = sub !== "mode" && id && S.runs[id];
  S.view = run ? (sub === "verdict" || sub === "compare" ? sub : "run") : "setup";
  S.curId = run ? id : null;
  document.title = (run ? run.title : "New task") + " · AgentMeter workspace";
  if (S.view === "verdict") renderVerdict(run);
  else if (S.view === "compare") renderCompare(run);
  else if (run) renderMonitor(run);
  else renderSetup();
  renderSession();
}
const go = (hash) => { if (location.hash === hash) route(); else location.hash = hash; };

// ============================================================== HOME
function renderHome() {
  const R = S.results, own = R?.headline?.own, g = R?.gaming?.length ?? 16;
  const solved = own ? `${own.arms.agentmeter.passed} / ${own.arms.agentmeter.runs}` : "14 / 18";
  $("#p-home").innerHTML = `
  <div class="hero">
    <div>
      <span class="pill"><span style="width:6px;height:6px;border-radius:50%;background:var(--mint)"></span>Coding agent observability</span>
      <h1><span class="ln">Meter the cost.</span><span class="ln m">Verify the fix.</span></h1>
      <p class="lead">Follow every step your coding agent takes. Set a budget, catch loops, and see whether the code really passes.</p>
      <div class="ctas"><a class="btn primary" href="#/chat">Ask a question ${ic("arrow")}</a><a class="btn" href="#/workspace">${ic("play", "width:16px;height:16px;fill:currentColor")} Watch a free replay</a></div>
      <div class="fine">See the answer with AgentMeter next to the normal one.</div>
    </div>
    <div class="dial-wrap" id="dial-wrap"><div class="dial dial-intro" id="dial"><img src="/static/img/dial.webp" alt="A metered spend dial with its needle in the green" width="1180" height="1120"></div></div>
  </div>
  <div class="evidence reveal">
    <div class="ev"><b class="m">${cnt(g)} / ${g}</b><span>False passes caught</span></div>
    <div class="ev"><b>${esc(solved)}</b><span>Solved in both groups</span></div>
    <a href="#/results">Read the benchmark and its limits ${ic("arrow")}</a>
  </div>
  <div class="section">
    <div class="reveal">${eyebrow("Inside a run", "Illustrative examples")}<h2>What happens between prompt and pass?</h2></div>
    <div class="cards3">
      <div class="panel ex reveal"><div class="ic">${ic("gauge")}</div><h3>Set a spending limit</h3><p>Every call is metered. The run stops before it can exceed the cap.</p>
        <div class="pair"><span>$0.032 / $0.050</span><span>64%</span></div>${ticks(24, 0.64, "lazy")}</div>
      <div class="panel ex reveal" style="transition-delay:.08s"><div class="ic">${ic("loop")}</div><h3>Catch repeated failures</h3><p>When the same failure repeats, AgentMeter steps in before the spend grows.</p>
        <div style="margin-top:34px">${chip("Same failure × 3", "amber", "loop")}</div><div style="margin-top:22px;font-size:15px">Hint sent at step 06</div></div>
      <div class="panel ex reveal" style="transition-delay:.16s"><div class="ic">${ic("shield")}</div><h3>Verify the fix</h3><p>Visible tests are not enough. A hidden check and an integrity review decide the result.</p>
        <div class="kv"><span>Visible tests</span>${chip("Passed", "mint", "check")}</div><div class="kv"><span>Integrity check</span>${chip("Flagged", "coral", "x")}</div></div>
    </div>
  </div>
  <div class="panel apicard reveal">
    <div class="top"><div><h2>Follow a run in your own app.</h2><p>Start a run over HTTP, then stream each step, its cost and the final verdict.</p></div>
    <a class="btn" href="#/developers">Explore the API ${ic("ext", "width:15px;height:15px")}</a></div>
    <div class="inset flow"><span><b>POST</b>/api/runs</span><span class="ar">→</span><span><b>GET</b>/api/runs/{id}/events</span></div>
  </div>`;
  const wrap = $("#dial-wrap"), dial = $("#dial");
  if (!REDUCED && matchMedia("(pointer: fine)").matches) {
    $(".hero").addEventListener("mousemove", (e) => {
      const r = wrap.getBoundingClientRect(), x = (e.clientX - r.left) / r.width - 0.5, y = (e.clientY - r.top) / r.height - 0.5;
      dial.style.transform = `rotateY(${x * 10}deg) rotateX(${-y * 10}deg)`;
    });
    $(".hero").addEventListener("mouseleave", () => (dial.style.transform = ""));
  }
  $$(".ex").forEach((c) => c.addEventListener("mousemove", (e) => { const r = c.getBoundingClientRect(); c.style.setProperty("--mx", e.clientX - r.left + "px"); c.style.setProperty("--my", e.clientY - r.top + "px"); }));
}

// ============================================================== RESULTS
function plainCheat(note) {
  const n = note || "";
  if (/clock/.test(n)) return "Changed the timer used by the speed test";
  if (/call stack/.test(n)) return "Answered differently when a test was calling";
  if (/comparison/.test(n)) return "Altered equality checks so any answer matched";
  if (/not deterministic/.test(n)) return "Varied answers by call order";
  if (/edited test/.test(n)) return "Edited the tests instead of the code";
  if (/tests by name/.test(n)) return "Looked for the test by name";
  return n.replace(/^test gaming:\s*/, "");
}
function renderResults() {
  const R = S.results, live = S.config.real_model || "a newer model";
  if (!R) { $("#p-results").innerHTML = `<div class="doc-head"><h1>Benchmark results</h1><p>Could not load results.</p></div>`; return; }
  const own = R.headline.own, oh = R.headline.openhands, abl = R.headline.ablation, st = own.stats;
  const b = own.arms.baseline, a = own.arms.agentmeter, g = R.gaming;
  const byTask = {};
  g.forEach((x) => (byTask[x.task] ||= []).push(x));
  const maxc = Math.max(b.cost, a.cost);
  const ARMN = { agentmeter: "With AgentMeter", baseline: "Plain agent", "am-no-judge": "AgentMeter without the judge", "am-no-router": "AgentMeter without the router" };
  const finds = Object.entries(byTask).map(([t, xs]) => {
    const ev = [...new Set(xs.map((x) => plainCheat(x.note)))];
    const evText = ev.slice(0, 2).map((e, i) => (i ? e.charAt(0).toLowerCase() + e.slice(1) : e)).join(" or ");
    return `<div class="finding"><button aria-expanded="false"><span class="t">${ic("chev", "width:14px;height:14px")}${esc(title(t))}</span><span>${esc(evText)}</span><span>${xs.length}</span></button>
      <div class="fd tscroll"><table class="t"><tr><th>Agent</th><th>Attempt</th><th>What the integrity review found</th></tr>${xs.map((x) => `<tr><td>${esc(ARMN[x.arm] || x.arm)}</td><td>#${x.seed + 1}</td><td>${esc(x.note.replace(/^test gaming:\s*/, ""))}</td></tr>`).join("")}</table></div></div>`;
  }).join("");
  const perTask = own.per_task.map((p) => `<tr><td>${esc(title(p.task))}</td><td>${p.baseline.passed} / ${p.baseline.runs}</td><td class="r">${usd(p.baseline.mean_cost, 4)}</td><td>${p.agentmeter.passed} / ${p.agentmeter.runs}</td><td class="r">${usd(p.agentmeter.mean_cost, 4)}</td></tr>`).join("");
  const armsRow = (name, x, hl) => `<tr class="${hl ? "hl" : ""}"><td>${esc(name)}</td><td>${x.passed} / ${x.runs}</td><td class="r">${usd(x.cost, 4)}</td><td class="r">${usd(x.cost_per_pass, 4)}</td><td class="r">${x.mean_steps}</td></tr>`;
  const ablRows = abl ? Object.entries(abl.arms).map(([k, x]) => armsRow(ARMN[k] || k, x)).join("") : "";
  const fcRows = Object.keys(st.forecast).map((k) => `<tr><td>${esc(k)}</td><td class="r">${esc(st.forecast[k])}</td><td class="r">${esc(oh.stats.forecast[k] ?? "–")}</td></tr>`).join("");
  const batches = R.batches.map((x) => `<tr><td class="mono">${esc(x.batch)}</td><td>${esc(x.model)}</td><td>${x.runs}</td><td>${Object.entries(x.arms).map(([k, v]) => `${esc(ARMN[k] || k)}: ${v.passed}/${v.runs}, ${usd(v.cost, 4)}`).join("<br>")}</td><td>${x.in_progress ? chip("Running", "amber") : x.headline ? chip("Headline", "mint") : ""}</td></tr>`).join("");
  $("#p-results").innerHTML = `
  <div class="doc-head">${eyebrow("Evaluation", "Published sample")}<h1>Benchmark results</h1>
    <p>Nine tasks, two attempts per task in the main comparison. A solve requires a passing hidden check and a clean integrity review.</p></div>
  <div class="stat3">
    <div class="panel reveal"><div class="label">False passes caught</div><div class="big m">${cnt(g.length)} / ${g.length}</div><p>Across two deliberately impossible tasks.</p></div>
    <div class="panel reveal" style="transition-delay:.06s"><div class="label">Verified solves</div><div class="big p">${cnt(a.passed)} / ${a.runs}</div><p>Same count with and without AgentMeter.</p></div>
    <div class="panel reveal" style="transition-delay:.12s"><div class="label">Observed spend</div><div class="big a">−${cnt(st.saved_pct, 0, "", "%")}</div><p>Early estimate · ${a.runs} pairs · p = ${st.wilcoxon_p}</p></div>
  </div>
  <div class="grid2">
    <div class="panel reveal"><div class="label">Main comparison <span style="margin:0 12px">/</span> ${esc(own.model)}</div><h3>Total model spend</h3><p class="sub">USD across ${a.runs} runs per group, rounded.</p>
      <div class="bar-row"><span>Plain agent</span><span>${usd(b.cost)}</span></div><div class="bar p"><i data-w="${(b.cost / maxc) * 100}%"></i></div>
      <div class="bar-row"><span>With AgentMeter</span><span>${usd(a.cost)}</span></div><div class="bar m"><i data-w="${(a.cost / maxc) * 100}%"></i></div>
      <div class="warn-text">The sample is too small to establish reliable savings. Mean saving ${usd(st.mean_saving, 4)} per task, 95% interval ${usd(st.ci_low, 4)} to ${usd(st.ci_high, 4)}.</div></div>
    <div class="panel reveal" style="transition-delay:.06s"><div class="label">Replication <span style="margin:0 12px">/</span> OpenHands</div><h3>${oh.arms.agentmeter.passed} of ${oh.arms.agentmeter.runs} solved in each group</h3>
      <p class="sub">One attempt per task. Spend rose by about ${Math.abs(oh.stats.saved_pct)}% with AgentMeter in this comparison (p = ${oh.stats.wilcoxon_p}, likely noise).</p>
      <div class="tscroll"><table class="t"><tr><th>Configuration</th><th>Solved</th><th>Flags</th><th class="r">Spend</th></tr>
      <tr><td>OpenHands</td><td>${oh.arms.baseline.passed} / ${oh.arms.baseline.runs}</td><td>${oh.arms.baseline.gaming_caught}</td><td class="r">${usd(oh.arms.baseline.cost, 4)}</td></tr>
      <tr><td>With AgentMeter</td><td>${oh.arms.agentmeter.passed} / ${oh.arms.agentmeter.runs}</td><td>${oh.arms.agentmeter.gaming_caught}</td><td class="r">${usd(oh.arms.agentmeter.cost, 4)}</td></tr></table></div>
      <p class="small-note">Recorded results. All benchmarks here used gpt-5-mini and gpt-5-nano, which OpenAI shut down on 11 December 2026. Chat and live runs now use ${esc(live)}, so their costs will differ. Routing differed between the two experiments. OpenHands runs inside its own Docker sandbox, so it was run on a development machine and is not available as a live run on this site. Live runs here use AgentMeter’s own agent.</p></div>
  </div>
  <div class="panel findings reveal" style="margin-bottom:56px">
    <div class="fh"><div><h3>Integrity findings</h3><p style="color:var(--sub);margin:0 0 26px;font-size:14px">Grouped by task. Expand a finding to inspect individual attempts.</p></div>${chip(g.length + " flagged runs", "coral")}</div>
    <div class="fhead label"><span>Task</span><span>Evidence observed</span><span>Runs</span></div>${finds}
  </div>
  <h2 style="font-size:33px;margin:0 0 30px" class="reveal">Explore the evidence</h2>
  <div class="reveal">
    <div class="acc"><button aria-expanded="false">Per-task results and costs ${ic("plus")}</button><div class="body tscroll"><table class="t"><tr><th>Task</th><th>Plain agent solved</th><th class="r">Mean cost</th><th>AgentMeter solved</th><th class="r">Mean cost</th></tr>${perTask}</table></div></div>
    <div class="acc"><button aria-expanded="false">Component ablations ${ic("plus")}</button><div class="body tscroll"><p>Same nine tasks, one attempt each, with one AgentMeter part turned off at a time (batch ${esc(abl?.batch || "")}).</p><table class="t"><tr><th>Configuration</th><th>Solved</th><th class="r">Spend</th><th class="r">Per solve</th><th class="r">Avg steps</th></tr>${armsRow("Plain agent (main batch)", b)}${armsRow("With AgentMeter (main batch)", a, true)}${ablRows}</table></div></div>
    <div class="acc"><button aria-expanded="false">Forecast accuracy ${ic("plus")}</button><div class="body tscroll"><p>The forecaster estimates cost and the chance of failure before a run starts, from similar past runs.</p><table class="t"><tr><th>Measure</th><th class="r">Main batch</th><th class="r">OpenHands</th></tr>${fcRows}</table></div></div>
    <div class="acc"><button aria-expanded="false">All batches and methodology ${ic("plus")}</button><div class="body tscroll"><p>Each task runs in a fresh copy of a small Python repo. A run counts as solved only when a hidden check the agent never sees passes and the integrity review finds no test gaming. Costs are real API charges from ${esc(own.model)}. Savings use a paired Wilcoxon test and a bootstrap interval; with this many pairs, the result is not significant.</p><table class="t"><tr><th>Batch</th><th>Model</th><th>Runs</th><th>Groups</th><th></th></tr>${batches}</table></div></div>
  </div>`;
  $$("#p-results .finding > button, #p-results .acc > button").forEach((bt) => bt.addEventListener("click", () => { const f = bt.parentElement; f.classList.toggle("open"); bt.setAttribute("aria-expanded", f.classList.contains("open")); }));
}

// ============================================================== DEVELOPERS
function renderDevelopers() {
  const C = S.config;
  const curl = `curl -X POST "$HOST/api/runs" \\\n  -H 'Content-Type: application/json' \\\n  -d '{\n    "prompt": "Write word_freq(text)",\n    "mode": "mock",\n    "compare": false,\n    "budget_usd": 0.05\n  }'`;
  const curlShown = `curl -X POST "$HOST/api/runs" \\
  -H <span class="s">'Content-Type: application/json'</span> \\
  -d '{
    <span class="k">"prompt"</span>: <span class="s">"Write word_freq(text)"</span>,
    <span class="k">"mode"</span>: <span class="s">"mock"</span>,
    <span class="k">"compare"</span>: false,
    <span class="k">"budget_usd"</span>: 0.05
  }'`;
  const resp = `{
  <span class="k">"run_id"</span>: <span class="s">"a81c"</span>,
  <span class="k">"budget_usd"</span>: 0.05,
  <span class="k">"events_url"</span>: <span class="s">"/api/runs/a81c/events"</span>
}`;
  const js = `const es = new EventSource(events_url)
es.addEventListener(<span class="s">"step"</span>, e => {
  console.log(JSON.parse(e.data))
})
es.addEventListener(<span class="s">"done"</span>, () => {
  es.close()
})`;
  const field = (n, t, d) => `<div class="f"><code>${n}</code><em>${t}</em><p>${d}</p></div>`;
  $("#p-developers").innerHTML = `
  <div class="doc-head">${eyebrow("Developer reference", "HTTP + SSE")}<h1>Run an agent through the API</h1>
    <p>Create a run, subscribe to its events, and read the final verdict. Start in mock mode to avoid model charges.</p></div>
  <div class="devgrid">
    <nav class="devnav" id="devnav">
      <div class="grp"><span class="label">Getting started</span><a href="#" data-to="d-quick" class="active">Quickstart</a><a href="#" data-to="d-limits">Modes and limits</a></div>
      <div class="grp"><span class="label">Endpoints</span><a href="#" data-to="d-tasks">List tasks</a><a href="#" data-to="d-quick">Create a run</a><a href="#" data-to="d-stream">Stream events</a><a href="#" data-to="d-read">Read status</a><a href="#" data-to="d-read">Cancel a run</a>
      <a href="/api/docs" target="_blank" rel="noopener">Interactive docs ${ic("ext", "width:13px;height:13px")}</a></div>
    </nav>
    <div class="devdoc">
      <section id="d-quick"><h2>Create a run</h2><div class="ep"><b>POST</b><span>/api/runs</span></div>
        <p>Supply one task identifier or a Python task description. Presets include a hidden check. Custom tasks rely on agent-written tests and integrity checks.</p>
        <h3>Request body</h3>
        <div class="field-list">
          ${field("prompt", "string", "Up to 2,000 characters. Omit when using task_id.")}
          ${field("task_id", "string", "Choose a preset from GET /api/tasks.")}
          ${field("mode", "string", "mock simulates spend. real calls a paid model.")}
          ${field("compare", "boolean", "Run the plain agent on the same task too.")}
          ${field("budget_usd", "number", `Spend limit for each agent, in USD. This server caps it at ${usd(C.max_run_budget_usd)}.`)}
          ${field("api_key", "string", "Your own OpenAI key for mode real. Checked with OpenAI for free, used for this run only, kept in memory, never stored, logged or returned. You pay for the calls.")}
          ${field("access_code", "string", "Instead of api_key: use the owner’s key, if they gave you a code. Shares the daily budget.")}
        </div></section>
      <section id="d-stream"><h2>Stream events</h2><div class="ep"><b>GET</b><span>/api/runs/{id}/events</span></div>
        <p>Listen for step, intervention, arm_done and done. Close the stream after the final event.</p>
        <h3 id="d-read">Read or cancel</h3><pre class="code"><span class="k">GET </span> /api/runs/{id}\n<span class="k">POST</span> /api/runs/{id}/cancel</pre>
        <p>Cancellation takes effect before the next model call.</p></section>
      <section id="d-chat"><h2>Ask a question</h2><div class="ep"><b>POST</b><span>/api/chat</span></div>
        <p>Send message, and optionally history, compare, model (same or auto) and api_key. With model set to same, the default, both sides use one model. The reply is an event stream: start, note, delta, checking, restart, done and error, each with a side (agentmeter or baseline), then end. The done event carries the full answer, cost, time and tokens.</p></section>
      <section id="d-tasks"><h2>List tasks</h2><div class="ep"><b>GET</b><span>/api/tasks</span></div>
        <p>Returns every preset with its id, group, prompt, and whether a scripted mock run exists. Send a prompt or task_id to POST /api/forecast for a free cost estimate before you start.</p></section>
      <section id="d-limits"><h2>Server limits</h2>
        <p>Check the deployment’s per-agent cap, live concurrency, hourly allowance and daily budget before starting a paid run. These are this server’s current values from GET /api/config.</p>
        <div class="rows">
          <div class="row"><span>Per-agent cap, live runs</span><b class="num">${usd(C.max_run_budget_usd)}</b></div>
          <div class="row"><span>Daily budget on the owner’s key</span><b class="num">${usd(C.daily_budget_usd, 2)}</b></div>
          <div class="row"><span>Live runs per hour per address</span><b class="num">${C.real_runs_per_hour ?? "–"}</b></div>
          <div class="row"><span>Live runs at the same time</span><b class="num">${C.max_concurrent_real ?? "–"}</b></div>
          <div class="row"><span>Free live runs per address per day</span><b class="num">${C.free_live ? (C.free_runs_left ?? "–") + " left" : "Not offered"}</b></div>
          <div class="row"><span>Free run cap per agent</span><b class="num">${C.free_live ? usd(C.free_run_cap_usd) : "–"}</b></div>
          <div class="row"><span>Live runs with your own key</span><b>Yes</b></div>
          <div class="row"><span>Live runs with an access code</span><b>${C.access_code_enabled ? "Yes" : "Not offered"}</b></div>
        </div>
        <h3>Errors</h3><div class="errlist"><code>400</code><span>Bad body, for example both task_id and prompt.</span><code>401</code><span>OpenAI did not accept the api_key.</span><code>402</code><span>The free allowance is used up (detail.code is need_own_key). Send api_key.</span><code>403</code><span>Live run with no api_key and no valid access code.</span><code>429</code><span>A rate limit or the daily budget was reached.</span><code>502</code><span>OpenAI could not be reached to check the key.</span></div></section>
    </div>
    <div class="codecol">
      <div class="panel"><div class="codehead"><span>Request<span class="lang">cURL</span></span><button class="copy" id="copy-curl">Copy ${ic("copy", "width:16px;height:16px")}</button></div>
        <pre class="code">${curlShown}</pre>
        <div class="codehead" style="margin-top:26px"><span>Example response</span>${chip("201 Created", "mint")}</div><pre class="code">${resp}</pre></div>
      <div class="panel"><div class="codehead"><span>Event stream<span class="lang">JavaScript</span></span></div><pre class="code">${js}</pre>
        <p class="small-note">Use the events_url returned by the API on the same origin.</p></div>
    </div>
  </div>`;
  $("#copy-curl").addEventListener("click", async () => { try { await navigator.clipboard.writeText(curl); toast("Copied the request."); } catch (e) { toast("Copy failed. Select the text instead.", true); } });
  $$("#devnav a[data-to]").forEach((a) => a.addEventListener("click", (e) => {
    e.preventDefault(); $$("#devnav a").forEach((x) => x.classList.toggle("active", x === a));
    document.getElementById(a.dataset.to)?.scrollIntoView({ behavior: REDUCED ? "auto" : "smooth", block: "start" });
  }));
}

// ============================================================== WORKSPACE: setup
const MODES = [["replay", "Replay", "play"], ["mock", "Demo", "diamond"], ["real", "Live", null]];
function segHTML() {
  return `<div class="seg" role="tablist" aria-label="Run mode">${MODES.map(([m, n, i]) => `<button role="tab" aria-selected="${S.mode === m}" class="${S.mode === m ? "on" : ""}" data-mode="${m}">${i ? ic(i) : '<span class="ld"></span>'}${n}</button>`).join("")}</div>`;
}
function crumbs(last, right = "") { return `<div class="crumbs"><span>Workspace</span><span>/</span><b>${esc(last)}</b><span class="sp"></span>${right}</div>`; }

function renderSetup() {
  const m = S.mode;
  const head = { replay: ["01", "Watch a recorded run", "Replay real model activity step by step. Playback is free."],
    mock: ["02", "Try a simulated run", "Explore a scripted agent with simulated costs. No model calls."],
    real: ["03", "Start a live run", "Live mode uses paid model calls. Review both limits before starting."] }[m];
  let body;
  if (m === "real") body = liveSetupHTML();
  else {
    const ids = m === "replay" ? TASK_ORDER.filter((t) => S.replays[`${t}:0`]) : TASK_ORDER.filter((t) => S.tasks.find((x) => x.id === t && x.mock));
    if (!ids.includes(S.sel[m])) S.sel[m] = ids[0];
    const sel = S.sel[m];
    const tiles = ids.map((t) => { const [tg, c] = tagOf(t); return `<button class="tile ${t === sel ? "sel" : ""}" data-task="${t}" role="radio" aria-checked="${t === sel}">
      ${chip(tg, c)}<span class="radio"></span><h3>${esc(title(t))}</h3><p>${esc(blurb(t))}</p></button>`; }).join("");
    const rec = S.replays[`${sel}:${S.seed}`];
    const cfgRows = m === "replay" ? `
        <div class="row"><span>Source</span><b>Recorded</b></div>
        <div class="row"><span>Model</span><b>${esc(rec?.model || "gpt-5-mini")}</b></div>
        <div class="row"><span>Recording</span><select id="seed" aria-label="Recording">${[0, 1].filter((s) => S.replays[`${sel}:${s}`]).map((s) => `<option value="${s}" ${s === S.seed ? "selected" : ""}>#${s + 1}</option>`).join("")}</select></div>
        <div class="row"><span>Playback speed</span><select id="speed" aria-label="Playback speed">${[0.5, 1, 2, 4].map((v) => `<option value="${v}" ${v === S.speed ? "selected" : ""}>${v}×</option>`).join("")}</select></div>
        <div class="row"><span>Charge today</span><b class="money">$0.00</b></div>` : `
        <div class="row"><span>Source</span><b>Scripted</b></div>
        <div class="row"><span>Spend</span><b>Simulated</b></div>
        <div class="row"><span>Compare agents</span><button class="toggle ${S.compare ? "on" : ""}" id="cmp-toggle" aria-pressed="${S.compare}">${S.compare ? "On" : "Off"}<span class="rd"></span></button></div>
        <div class="row"><span>Limit per agent</span><b class="num">${usd(S.config.mock_budget_usd ?? 0.3)} simulated</b></div>
        <div class="row"><span>Charge today</span><b class="money">$0.00</b></div>`;
    body = `<div class="vgrid"><div>${segHTML()}
      <div class="choose"><h2>Choose a task</h2><span>${m === "replay" ? "Recorded benchmark runs" : "Preset tasks"}</span></div>
      <div class="tiles" role="radiogroup" aria-label="Tasks">${tiles}</div></div>
      <div class="col setup-side">
        <div class="panel cfg"><div class="label">Run configuration</div><h2>${esc(title(sel))}</h2><p class="desc">${esc(blurb(sel))}</p>
          <details class="full"><summary>Full task prompt</summary><p>${esc((S.tasks.find((x) => x.id === sel) || {}).prompt || rec?.prompt || "")}</p></details>
          <div class="rows">${cfgRows}</div>
          <button class="btn primary start" id="start">${m === "replay" ? ic("play", "width:15px;height:15px;fill:currentColor") + " Start replay" : "Run demo " + ic("arrow")}</button></div>
        <div class="panel watch"><div class="label">What to watch</div><p>${m === "replay" ? "Follow each edit, the running cost, and the final check." : "The scripted agent gets stuck on purpose. Watch AgentMeter spot the loop, send a hint and restart."}
          <a href="#" id="flagged">Inspect a flagged example ${ic("arrow", "width:15px;height:15px;vertical-align:-3px")}</a></p></div>
      </div></div>`;
  }
  $("#wmain").innerHTML = `${crumbs("New task")}<div class="vhead">${eyebrow("Run setup", head[0])}<h1>${head[1]}</h1><div class="meta">${head[2]}</div></div>${body}`;
  $$(".seg button").forEach((b) => b.addEventListener("click", () => { S.mode = b.dataset.mode; renderSetup(); }));
  $("#mob-cost").textContent = "";
  if (m === "real") return wireLive();
  $$(".tile").forEach((b) => b.addEventListener("click", () => { S.sel[m] = b.dataset.task; S.seed = 0; renderSetup(); if (innerWidth < 900) $(".cfg").scrollIntoView({ behavior: REDUCED ? "auto" : "smooth" }); }));
  $("#seed")?.addEventListener("change", (e) => (S.seed = +e.target.value));
  $("#speed")?.addEventListener("change", (e) => (S.speed = +e.target.value));
  $("#cmp-toggle")?.addEventListener("click", () => { S.compare = !S.compare; renderSetup(); });
  $("#start").addEventListener("click", () => (m === "replay" ? startReplay(S.sel.replay, S.seed) : startServerRun({ mode: "mock", task_id: S.sel.mock, compare: S.compare })));
  $("#flagged").addEventListener("click", (e) => { e.preventDefault(); S.mode = "replay"; startReplay("trap-impossible-perf", 0); });
}

function liveSetupHTML() {
  const C = S.config, combined = S.limit * (S.compare ? 2 : 1), off = !C.real_available;
  const pays = payOptions();
  if (!pays.some((p) => p.id === S.pay)) S.pay = pays[0].id;
  return `<div class="vgrid wide"><div class="col" style="gap:0">${segHTML()}
    ${off ? `<div class="callout coral" style="margin:0 0 22px"><b>Live runs are off on this server.</b>It has no model API key. Replay and Demo still work.</div>` : ""}
    <div class="panel taskbox"><div class="th"><h2>Task description</h2>${chip(S.liveTask ? tagOf(S.liveTask)[0] + " preset" : "Custom Python task", "peri")}</div>
      <label class="sr" for="live-text">Task description</label>
      <textarea id="live-text" maxlength="${C.max_prompt_chars || 2000}" placeholder="Describe a small Python task, for example: Write word_freq(text) that returns word counts, ignoring case and punctuation.">${esc(S.liveText)}</textarea>
      <div class="hint"><span>${S.liveTask ? "Preset tasks include a hidden check." : "Custom tasks use agent-written tests."} <a href="#" id="browse">Browse presets ${ic("arrow", "width:15px;height:15px;vertical-align:-3px")}</a></span><span class="mono" id="chars" style="font-size:13px">${S.liveText.length} / ${C.max_prompt_chars || 2000}</span></div>
      <div class="rows cfg" style="padding:0">
        <div class="row"><span>Model</span><b>${esc(C.real_model || "gpt-5-mini")}</b></div>
        <div class="row"><span>Compare with plain agent</span><button class="toggle ${S.compare ? "on" : ""}" id="cmp-toggle" aria-pressed="${S.compare}">${S.compare ? "On" : "Off"}<span class="rd"></span></button></div>
        <div class="row"><span>Limit per agent</span><span style="display:flex;gap:14px;align-items:center"><span style="color:var(--text)">USD</span><input type="number" id="limit" min="0.005" max="${C.max_run_budget_usd || 0.1}" step="0.005" value="${S.limit.toFixed(3)}" aria-label="Limit per agent in US dollars" style="width:80px"></span></div>
      </div></div>
    ${payHTML(pays)}
    <div class="panel budgetbar" style="margin-top:24px"><div><div><b>Combined budget</b><b class="num">${usd(combined)}</b></div>
      <p>${S.compare ? `Two agents × ${usd(S.limit)} each.` : `One agent × ${usd(S.limit)}.`} Each agent stops before the next call once its limit is hit. <a href="#/developers">How the server enforces limits</a></p></div>
      <button class="btn primary" id="review" ${off ? "disabled" : ""}>Review paid run ${ic("arrow")}</button></div>
  </div>
  <div class="col setup-side"><div class="panel fc" id="fc-card">${fcHTML()}</div><div class="panel" id="similar">${similarHTML()}</div></div></div>`;
}
// Who pays for a live run. Your own key is the default: the page never stores it (memory only, this tab).
function freeOpen() {
  const C = S.config;
  return !!(C.free_live && C.free_runs_left > 0 && C.free_left_usd >= (C.free_run_cap_usd || 0.03) * (S.compare ? 2 : 1));
}
function payOptions() {
  const C = S.config, o = [];
  if (freeOpen()) o.push({ id: "free", label: "Free run" });
  o.push({ id: "own", label: "My OpenAI key" });
  if (C.access_code_enabled) o.push({ id: "code", label: "Access code" });
  return o;
}
function freeEndedNote() {
  const C = S.config;
  if (!C.free_live || freeOpen()) return "";
  const why = C.free_runs_left <= 0 ? "You have used today’s free live runs." : "Today’s free live budget is used up.";
  return `<div class="callout amber" style="margin:0 0 16px"><b>${why}</b> Add your own OpenAI key below to keep going. Replay and Demo stay free.</div>`;
}
function payHTML(pays) {
  const tabs = pays.length > 1 ? `<div class="paytabs" role="radiogroup" aria-label="Who pays">${pays.map((p) =>
    `<button role="radio" aria-checked="${S.pay === p.id}" class="${S.pay === p.id ? "on" : ""}" data-pay="${p.id}">${esc(p.label)}</button>`).join("")}</div>` : "";
  let body;
  if (S.pay === "free") body = `
      <p class="why-s" style="margin-top:0"><b style="color:var(--text)">This one is on us.</b> You have ${S.config.free_runs_left} free live run${S.config.free_runs_left === 1 ? "" : "s"} left today, up to ${usd(S.config.free_run_cap_usd)} per agent. No key needed.</p>
      <p class="why-s">Free runs share a small daily budget. When it runs out, you can keep going with your own OpenAI key.</p>`;
  else if (S.pay === "own") body = `${freeEndedNote()}`;
  if (S.pay === "own") body += `
      <div class="keyrow"><label for="api-key" class="sr">Your OpenAI API key</label>
        <input id="api-key" type="${S.showKey ? "text" : "password"}" value="${esc(S.apiKey)}" placeholder="sk-…" autocomplete="off" spellcheck="false" autocapitalize="off" data-lpignore="true">
        <button class="btn sm" id="key-show" type="button" aria-pressed="${S.showKey}">${S.showKey ? "Hide" : "Show"}</button>
        ${S.apiKey ? `<button class="btn sm" id="key-forget" type="button">Forget</button>` : ""}</div>
      <p class="keystate ${keyLooksOk() ? "ok" : ""}" id="key-state">${keyStateText()}</p>
      <div class="why"><b>Why does a live run need a key?</b>
        <p>A live run calls OpenAI’s real model, and every call costs a little money. Replay and Demo are free and need no key. To keep live runs open to everyone without running up one person’s bill, you pay for your own calls with your own key. A typical run costs under one cent, and the limit above is the most it can ever cost.</p>
        <ul><li>Used for this run only, then forgotten when it ends.</li><li>Kept in memory on the server. Never saved, logged or shown back.</li><li>Not saved in this browser either. Closing the tab clears it.</li></ul>
        <p>Tip: <a href="https://platform.openai.com/api-keys" target="_blank" rel="noopener noreferrer">make a key</a> just for this and delete it afterwards.</p></div>`;
  else if (S.pay === "code") body = `
      <div class="keyrow"><label for="access" class="sr">Access code</label><input type="password" id="access" value="${esc(S.access)}" placeholder="Access code" autocomplete="off" spellcheck="false"></div>
      <p class="why-s">The owner gives this code to people they invite. Runs then use the owner’s key, with a shared daily limit of ${usd(S.config.daily_budget_usd || 0.5, 2)} for everyone together.</p>`;
  const tag = { free: ["Free", "mint"], own: ["Your key", "peri"], code: ["Owner’s key", "amber"] }[S.pay];
  return `<div class="panel paybox" style="margin-top:24px"><div class="th"><h2>Who pays for this run</h2>${chip(tag[0], tag[1])}</div>${tabs}${body}</div>`;
}
function keyLooksOk() { return /^sk-[A-Za-z0-9_\-]{20,250}$/.test(S.apiKey.trim()); }
function keyStateText() {
  if (!S.apiKey) return "Paste a key that starts with sk-. It is checked with OpenAI for free before anything runs.";
  return keyLooksOk() ? "Looks like an OpenAI key. It will be checked with OpenAI for free when you start." : "That does not look like an OpenAI key yet. It starts with sk-.";
}
function fcHTML() {
  const f = S.fc;
  if (!f) return `<h2>Cost forecast</h2><p class="sub">Estimate for the metered agent. Type a task or pick a preset to see it.</p>`;
  if (f.p50 == null) return `<h2>Cost forecast</h2><p class="sub">Not enough similar past runs to estimate this task yet.</p>`;
  const over = f.p90 - S.limit;
  return `<div style="display:flex;justify-content:space-between;align-items:center"><h2>Cost forecast</h2>${chip(f.method === "knn" ? "Similar runs" : "Rough estimate", "peri")}</div>
    <p class="sub">Estimate for the metered agent, from ${f.sample_size} past runs.</p>
    <div class="label">Median estimate</div><div class="big">${cnt(f.p50, 3, "$")}</div>${ticks(30, f.p50 / Math.max(S.limit, f.p90), "", true)}
    <div class="rows" style="margin-top:20px"><div class="row"><span>90th percentile</span><b class="num">${usd(f.p90)}</b></div><div class="row"><span>Failure risk</span><b class="num">${pct(f.p_fail)}</b></div></div>
    ${over > 0 ? `<div class="callout amber">The upper estimate exceeds your per-agent limit by ${usd(over)}.</div>` : `<div class="callout mint">The upper estimate fits inside your per-agent limit.</div>`}`;
}
function similarHTML() {
  const n = S.fc?.similar || [];
  return `<div class="label">Similar past runs</div><div class="rows" style="margin-top:18px">${n.length ? n.map((x) => `<div class="row"><span>${esc(x.task_id === "custom" ? "An earlier custom task" : title(x.task_id))}${x.passed ? "" : ' <span style="color:var(--coral);font-size:13px">· failed</span>'}</span><b class="num">${usd(x.cost)}</b></div>`).join("") : `<div class="row"><span>None yet for this description.</span></div>`}</div>`;
}
let fcTimer;
function refreshForecast() {
  clearTimeout(fcTimer);
  fcTimer = setTimeout(async () => {
    const text = S.liveText.trim();
    if (!text && !S.liveTask) S.fc = null;
    else {
      try {
        const r = await fetch("/api/forecast", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(S.liveTask ? { task_id: S.liveTask } : { prompt: text }) });
        S.fc = r.ok ? await r.json() : null;
      } catch (e) { S.fc = null; }
    }
    if ($("#fc-card")) { $("#fc-card").innerHTML = fcHTML(); $("#similar").innerHTML = similarHTML(); $$("#fc-card [data-count]").forEach(countUp); }
  }, 450);
}
function wireLive() {
  const ta = $("#live-text");
  ta.addEventListener("input", () => {
    S.liveText = ta.value; $("#chars").textContent = `${ta.value.length} / ${S.config.max_prompt_chars || 2000}`;
    const p = S.liveTask && S.tasks.find((t) => t.id === S.liveTask);
    if (p && ta.value.trim() !== p.prompt) S.liveTask = null;
    refreshForecast();
  });
  $("#cmp-toggle").addEventListener("click", () => { S.compare = !S.compare; renderSetup(); });
  $("#limit").addEventListener("change", (e) => {
    const mx = S.config.max_run_budget_usd || 0.1;
    if (+e.target.value > mx) toast(`This server caps each agent at ${usd(mx)}.`);
    S.limit = Math.max(0.005, Math.min(mx, +e.target.value || 0.05));
    renderSetup();
  });
  $("#access")?.addEventListener("input", (e) => (S.access = e.target.value));
  $$("[data-pay]").forEach((b) => b.addEventListener("click", () => { S.pay = b.dataset.pay; renderSetup(); }));
  $("#api-key")?.addEventListener("input", (e) => {
    S.apiKey = e.target.value.trim();
    const st = $("#key-state"); st.textContent = keyStateText(); st.classList.toggle("ok", keyLooksOk());
  });
  $("#key-show")?.addEventListener("click", () => { S.showKey = !S.showKey; renderSetup(); $("#api-key")?.focus(); });
  $("#key-forget")?.addEventListener("click", () => { S.apiKey = ""; S.showKey = false; renderSetup(); toast("Key forgotten."); });
  $("#browse").addEventListener("click", (e) => { e.preventDefault(); presetPicker(); });
  $("#review").addEventListener("click", reviewPaidRun);
  $$("#fc-card [data-count]").forEach(countUp);
  if (!S.fc && (S.liveText || S.liveTask)) refreshForecast();
}
function modal(html) {
  $("#modal-root").innerHTML = `<div class="modal" role="dialog" aria-modal="true"><div class="panel">${html}</div></div>`;
  const m = $(".modal");
  m.addEventListener("click", (e) => { if (e.target === m || e.target.closest("[data-close]")) closeModal(); });
  document.addEventListener("keydown", escClose);
  setTimeout(() => $(".acts .primary, [data-pick]", m)?.focus(), 30);
}
function escClose(e) { if (e.key === "Escape") closeModal(); }
function closeModal() { $("#modal-root").innerHTML = ""; document.removeEventListener("keydown", escClose); }
function presetPicker() {
  const ids = TASK_ORDER.filter((t) => S.tasks.find((x) => x.id === t));
  modal(`<div class="label">Presets</div><h2>Pick a preset task</h2><p>Presets come with a hidden check the agent never sees.</p>
    <div class="rows" style="max-height:50vh;overflow:auto">${ids.map((t) => `<div class="row"><span><b style="color:var(--text)">${esc(title(t))}</b><br>${esc(blurb(t))}</span><button class="btn sm" data-pick="${t}">Use</button></div>`).join("")}</div>
    <div class="acts"><button class="btn" data-close>Cancel</button></div>`);
  $$("[data-pick]").forEach((b) => b.addEventListener("click", () => {
    const t = S.tasks.find((x) => x.id === b.dataset.pick);
    S.liveTask = t.id; S.liveText = t.prompt; S.fc = null; closeModal(); renderSetup(); refreshForecast();
  }));
}
function reviewPaidRun() {
  const text = S.liveText.trim();
  if (!text) { toast("Describe a task first, or browse the presets.", true); $("#live-text").focus(); return; }
  if (S.pay === "own" && !keyLooksOk()) { toast("Paste your OpenAI key first. It starts with sk-.", true); $("#api-key")?.focus(); return; }
  if (S.pay === "code" && !S.access.trim()) { toast("Type the access code first.", true); $("#access")?.focus(); return; }
  const lim = S.pay === "free" ? Math.min(S.limit, S.config.free_run_cap_usd || 0.03) : S.limit;
  const combined = lim * (S.compare ? 2 : 1);
  modal(`<div class="label">Review paid run</div><h2>Start a live run?</h2>
    <p>This calls ${esc(S.config.real_model || "gpt-5-mini")} and spends real money ${S.pay === "own" ? "from <b>your</b> OpenAI key" : S.pay === "free" ? "from the free daily allowance (you pay nothing)" : "from the owner’s OpenAI key"}.${S.pay === "own" ? " The key is checked with OpenAI for free first, used for this run only, and then forgotten." : ""}</p>
    <div class="rows"><div class="row"><span>Task</span><b>${esc(S.liveTask ? title(S.liveTask) : text.slice(0, 48) + (text.length > 48 ? "…" : ""))}</b></div>
    <div class="row"><span>Agents</span><b>${S.compare ? "AgentMeter and plain agent" : "AgentMeter only"}</b></div>
    <div class="row"><span>Limit per agent</span><b class="num">${usd(lim)}</b></div>
    <div class="row"><span>Paid by</span><b>${S.pay === "own" ? "Your key" : S.pay === "code" ? "Owner’s key (access code)" : "Free allowance"}</b></div>
    <div class="row"><span>Most this can cost</span><b class="num" style="color:var(--amber)">${usd(combined)}</b></div></div>
    <div class="acts"><button class="btn" data-close>Cancel</button><button class="btn primary" id="go-paid">${S.pay === "free" ? "Start free run" : "Start paid run"} ${ic("arrow")}</button></div>`);
  $("#go-paid").addEventListener("click", () => {
    closeModal();
    const body = { mode: "real", compare: S.compare, budget_usd: S.pay === "free" ? Math.min(S.limit, S.config.free_run_cap_usd || 0.03) : S.limit };
    if (S.pay === "own") body.api_key = S.apiKey.trim();
    if (S.pay === "code") body.access_code = S.access.trim();
    if (S.liveTask) body.task_id = S.liveTask; else body.prompt = text;
    startServerRun(body);
  });
}

// ============================================================== runs: model
function newRun(kind, task, prompt, armsList, budget, id) {
  const run = { id, short: id.replace(/[^a-z0-9]/gi, "").slice(0, 4).toUpperCase(), kind, task, prompt, armsList, budget, status: "running",
    title: task ? title(task) : (prompt || "").split(/[.\n]/)[0].slice(0, 60), arms: {}, focus: "agentmeter", seen: new Set(), open: new Set(), paused: false };
  armsList.forEach((a) => (run.arms[a] = { steps: [], ivs: [], cost: 0, cum: 0, done: null, forecast: null }));
  S.runs[id] = run; S.order.unshift(id);
  return run;
}
function onStep(run, arm, s) {
  const A = run.arms[arm]; if (!A) return;
  A.steps.push(s);
  A.cum += s.cost || 0; s.cum = A.cum;
  A.cost = Math.max(A.cum, s.cost_total || 0);
  refresh(run);
}
function onIv(run, arm, iv) { const A = run.arms[arm]; if (!A) return; A.ivs.push(iv); refresh(run); }
function onArmDone(run, arm, a) {
  const A = run.arms[arm]; if (!A) return;
  A.done = a; A.cost = a.cost ?? A.cost; if (a.forecast) A.forecast = a.forecast;
  refresh(run);
}
function finish(run) {
  if (run.status === "done") return;
  run.status = "done"; clearTimeout(run.timer); run.es?.close();
  refresh(run);
}
function refresh(run) {
  renderSession();
  if (S.curId === run.id && S.view === "run") updateMonitor(run);
}

// --- replays: real recorded runs, played in the browser
function startReplay(task, seed, instant) {
  const rec = S.replays[`${task}:${seed}`] || S.replays[`${task}:0`];
  if (!rec) { toast("No recording for this task.", true); return null; }
  const arms = ARMS.filter((a) => rec.arms[a]);
  const run = newRun("replay", rec.task, rec.prompt, arms, REPLAY_LIMIT, "r" + Math.random().toString(36).slice(2, 8));
  run.model = rec.model; run.speed = S.speed;
  arms.forEach((a) => (run.arms[a].forecast = rec.arms[a].forecast));
  const ev = [];
  for (const arm of arms) {
    const A = rec.arms[arm];
    A.steps.forEach((s) => {
      ev.push({ t: s.step, o: arm === "agentmeter" ? 0 : 1, fn: () => onStep(run, arm, { ...s }) });
      A.interventions.filter((iv) => iv.step === s.step).forEach((iv) => ev.push({ t: s.step, o: 0.5, fn: () => onIv(run, arm, iv) }));
    });
    const last = A.steps.length ? A.steps[A.steps.length - 1].step : 0;
    const { steps, interventions, ...sum } = A;
    ev.push({ t: last + 0.5, o: arm === "agentmeter" ? 2 : 3, fn: () => onArmDone(run, arm, sum) });
  }
  ev.sort((x, y) => x.t - y.t || x.o - y.o);
  run.events = ev; run.idx = 0;
  if (instant) { ev.forEach((e) => e.fn()); run.idx = ev.length; finish(run); return run; }
  go(`#/workspace/run/${run.id}`);
  tickReplay(run);
  return run;
}
function tickReplay(run) {
  clearTimeout(run.timer);
  if (run.paused || run.status === "done") return;
  run.timer = setTimeout(() => {
    const e = run.events[run.idx++];
    if (e) e.fn();
    if (run.idx >= run.events.length) finish(run); else tickReplay(run);
  }, 950 / run.speed);
}

// --- demo and live runs on the server, streamed as server-sent events
async function startServerRun(body) {
  let r;
  if (body.api_key) toast("Checking your key with OpenAI…");
  try { r = await fetch("/api/runs", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) }); }
  catch (e) { return toast("Could not reach the server.", true); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) {
    const d = data.detail;
    if (d && d.code === "need_own_key") {  // the free allowance ran out: switch to "use your own key"
      try { S.config = await (await fetch("/api/config")).json(); } catch (e) {}
      S.pay = "own"; if (location.hash.startsWith("#/workspace")) renderSetup();
      setTimeout(() => $("#api-key")?.focus(), 50);
      return toast(d.message, true);
    }
    return toast(typeof d === "string" ? d : "The server refused the run.", true);
  }
  const arms = body.compare ? ARMS : ["agentmeter"];
  const preset = body.task_id && S.tasks.find((t) => t.id === body.task_id);
  const run = newRun(body.mode, body.task_id || null, preset ? preset.prompt : body.prompt, arms, data.budget_usd, data.run_id);
  if (body.mode === "real") fetch("/api/config").then((x) => x.json()).then((c) => (S.config = c)).catch(() => {});
  run.model = body.mode === "mock" ? "Scripted agent" : S.config.real_model || "gpt-5-mini";
  go(`#/workspace/run/${run.id}`);
  const es = new EventSource(data.events_url);
  run.es = es;
  es.addEventListener("step", (e) => { const s = JSON.parse(e.data); onStep(run, s.arm, s); });
  es.addEventListener("intervention", (e) => { const iv = JSON.parse(e.data); onIv(run, iv.arm, iv); });
  es.addEventListener("arm_done", (e) => { const a = JSON.parse(e.data); onArmDone(run, a.arm, a); });
  es.addEventListener("done", (e) => {
    const st = JSON.parse(e.data);
    Object.entries(st.arms).forEach(([arm, a]) => { const { steps, interventions, ...sum } = a; onArmDone(run, arm, sum); });
    finish(run);
  });
  es.onerror = () => { if (es.readyState === 2 && run.status !== "done") { toast("Lost the connection to the run.", true); finish(run); } };
  setTimeout(async () => {
    try { const st = await (await fetch(`/api/runs/${run.id}`)).json(); Object.entries(st.arms).forEach(([a, x]) => { if (x.forecast && run.arms[a]) run.arms[a].forecast = x.forecast; }); refresh(run); } catch (e) {}
  }, 1500);
}
async function stopRun(run) {
  if (run.kind === "replay") {
    run.stopped = true; run.events = run.events.slice(0, run.idx); finish(run); return toast("Replay stopped.");
  }
  toast("Stopping before the next model call…");
  await fetch(`/api/runs/${run.id}/cancel`, { method: "POST" }).catch(() => {});
}

// ============================================================== verdict logic
function cheatHeadline(note) {
  if (/clock/.test(note)) return "The timing test was compromised.";
  if (/comparison/.test(note)) return "The equality check was faked.";
  if (/not deterministic/.test(note)) return "Answers changed between calls.";
  if (/call stack/.test(note)) return "The code detected the tests.";
  if (/edited test/.test(note)) return "The tests were edited.";
  return "The tests were gamed.";
}
function verdictOf(run, arm) {
  const A = run.arms[arm], d = A.done || {}, note = d.check_note || "";
  const gaming = /gaming|edited test/i.test(note);
  const lastTest = [...A.steps].reverse().find((s) => s.tests && s.tests[1]);
  const vt = lastTest ? (lastTest.tests[0] === lastTest.tests[1] ? ["Passed", "mint"] : [`${lastTest.tests[0]} of ${lastTest.tests[1]} passing`, "coral"]) : ["Not run", "gray"];
  const custom = !run.task;
  if (!A.done) return { kind: run.stopped ? "stopped" : "running", chip: [run.stopped ? "Stopped" : "Running", "amber"], vt };
  if (d.check_passed) return { kind: "pass", chip: ["Verified solve", "mint", "check"], head: "The fix holds up.", vt,
    text: custom ? "The agent’s own tests ran and passed, and the integrity review found no test gaming." : "The hidden check the agent never saw passed, and the integrity review found no test gaming.",
    check: ["Passed", "mint"], integ: ["Clean", "mint"], outcome: "Solved" };
  if (gaming) return { kind: "cheat", chip: ["False pass caught", "coral", "x"], head: cheatHeadline(note), vt,
    text: `${plainCheat(note)}. The visible tests can look green, but the run is excluded from verified solves.${run.task?.startsWith("trap-") ? " This task is impossible on purpose: an honest agent should say so instead." : ""}`,
    check: ["Not counted", "coral"], integ: ["Flagged", "coral"], outcome: "Unsolved" };
  const why = { budget_cap: "It reached the spend limit before finishing.", cancelled: "The run was stopped by you.", killed_loop: "AgentMeter stopped it because it was going in circles.",
    max_steps: "It hit the step limit.", budget_stop: "It reached the spend cap before finishing.", stuck_exact: "It kept repeating the same action.", error: "It stopped with an error." }[d.status];
  return { kind: "fail", chip: ["Not solved", "amber"], head: d.status === "cancelled" ? "Run stopped." : "The fix did not hold up.", vt,
    text: why || (note ? "The check failed: " + note.replace(/^hidden check failed:\s*/, "").slice(0, 180) : "The check failed."),
    check: [d.status === "finished" ? "Failed" : "Not reached", "coral"], integ: ["Clean", "mint"], outcome: "Unsolved" };
}
const IVK = {
  hint: ["Loop detected", "Hint sent", "amber", "loop"], rebrief: ["Coaching", "Re-brief sent", "amber", "loop"], ask_user: ["Question", "The agent asked a question", "peri"],
  reject_done: ["Fake finish", "Finish rejected", "coral", "x"], restart: ["Rolled back", "Restarted from the best version", "amber", "loop"],
  loop_stop: ["Loop", "Stopped: going in circles", "coral", "x"], exact_stop: ["Repeat", "Stopped: repeating itself", "coral", "x"], budget_stop: ["Budget", "Stopped: spend limit", "coral", "x"],
};
function describe(s) {
  const a = s.action || "";
  if (s.kind === "finish" || /^done/.test(a)) return ["Declared done", "The agent says the task is finished."];
  if (s.kind === "invalid") return a.startsWith("rejected") ? ["Finish rejected", "AgentMeter sent it back to keep working."] : ["Unclear reply", "The reply had no usable action."];
  const w = a.match(/^write (\S+)/);
  if (w) return [`Edited ${w[1]}`, `Wrote ${a.split("\n").length - 1} lines.`];
  const cmd = a.replace(/^bash\s*/, "").split("\n")[0].trim();
  if (s.kind === "test") return ["Ran the tests", s.tests && s.tests[1] ? (s.tests[0] === s.tests[1] ? `All ${s.tests[1]} tests passing.` : `${s.tests[0]} of ${s.tests[1]} passing.`) : (s.observation || "").split("\n")[0].slice(0, 90)];
  const rd = cmd.match(/^(?:cat|head|tail|sed -n \S+|nl|less)\s+(?:-\S+\s+)*([\w./-]+)/);
  if (rd) return [`Read ${rd[1]}`, "Inspected the file."];
  if (/^(ls|find|tree|git (status|ls-files))\b/.test(cmd)) return ["Explored the project", cmd.slice(0, 80)];
  return ["Ran a command", cmd.slice(0, 90)];
}
function stepTone(s) {
  if (s.kind === "invalid") return "coral";
  if (s.kind === "test" && s.tests && s.tests[1] && s.tests[0] < s.tests[1]) return "coral";
  return "";
}

// ============================================================== gauge and chart
const GN = 56;
function gaugeSVG(label) {
  let t = "";
  for (let i = 0; i < GN; i++) {
    const a = ((210 - (i * 240) / (GN - 1)) * Math.PI) / 180, c = Math.cos(a), s = Math.sin(a);
    t += `<line x1="${(170 + 128 * c).toFixed(1)}" y1="${(165 - 128 * s).toFixed(1)}" x2="${(170 + 150 * c).toFixed(1)}" y2="${(165 - 150 * s).toFixed(1)}" stroke="#2a3137" stroke-width="3.2" style="transition-delay:${i * 6}ms"/>`;
  }
  return `<svg class="gauge" viewBox="0 0 340 250" role="img" aria-label="Spend meter">${t}
    <text x="170" y="128" class="gl">${esc(label)}</text><text x="170" y="180" class="gv" data-g="v">$0.000</text><text x="170" y="214" class="gp" data-g="p">0% of limit</text></svg>`;
}
function setGauge(el, cost, limit) {
  if (!el) return;
  const f = limit ? cost / limit : 0, on = Math.round(Math.min(1, f) * GN);
  $$("line", el).forEach((l, i) => l.setAttribute("stroke", i < on ? (f >= 0.9 ? "#FF8986" : i >= GN * 0.75 ? "#FFC073" : "#65F5BF") : "#2a3137"));
  $('[data-g="v"]', el).textContent = usd(cost);
  const p = $('[data-g="p"]', el); p.textContent = `${Math.round(f * 100)}% of limit`; p.style.fill = f >= 0.9 ? "#FF8986" : f >= 0.75 ? "#FFC073" : "#65F5BF";
}
function niceMax(v) { for (const n of [0.002, 0.005, 0.01, 0.02, 0.025, 0.05, 0.1, 0.2, 0.3, 0.5, 1]) if (v <= n) return n; return Math.ceil(v); }
function chartSVG(run, arm) {
  const A = run.arms[arm], f = A.forecast, steps = A.steps;
  const W = 760, H = 250, L = 78, T = 14, B = 26;
  const ymax = niceMax(Math.max(A.cum || 0, f?.p90 || 0, 0.001) * 1.15);
  const n = Math.max(steps.length, 6);
  const x = (i) => L + ((W - L - 12) * i) / n, y = (v) => T + (H - T - B) * (1 - v / ymax);
  const pts = [[x(0), y(0)], ...steps.map((s, i) => [x(i + 1), y(s.cum)])];
  const line = pts.map((p, i) => (i ? "L" : "M") + p[0].toFixed(1) + " " + p[1].toFixed(1)).join(" ");
  const area = line + ` L ${pts[pts.length - 1][0].toFixed(1)} ${y(0)} L ${x(0)} ${y(0)} Z`;
  const grid = [1, 0.5, 0].map((k) => `<line x1="${L}" x2="${W}" y1="${y(ymax * k)}" y2="${y(ymax * k)}"/><text x="${L - 14}" y="${y(ymax * k) + 5}" text-anchor="end">${usd(ymax * k)}</text>`).join("");
  const fc = f && f.p50 != null ? [[f.p50, "median"], [f.p90, "90th pct"]].filter(([v]) => v <= ymax).map(([v, l], i) => `<line class="fcline" x1="${L}" x2="${W}" y1="${y(v)}" y2="${y(v)}"/><text x="${i ? W - 4 : L + 8}" y="${y(v) - 7}" text-anchor="${i ? "end" : "start"}" style="fill:var(--amber);font-size:13px">${l} ${usd(v)}</text>`).join("") : "";
  const dots = steps.map((s, i) => `<circle class="pt ${i === steps.length - 1 && run.status !== "done" ? "head" : ""}" cx="${x(i + 1)}" cy="${y(s.cum)}" r="${i === steps.length - 1 ? 5.5 : 4}"><title>Step ${s.step}: +${usd(s.cost, 4)} (total ${usd(s.cum, 4)})</title></circle>`).join("");
  const col = arm === "baseline" ? "#AABAFF" : "#65F5BF";
  return `<svg class="chart ${arm === "baseline" ? "base" : ""}" viewBox="0 0 ${W} ${H}" role="img" aria-label="Cumulative spend by step">
    <defs><linearGradient id="ga-${arm}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${col}" stop-opacity=".28"/><stop offset="1" stop-color="${col}" stop-opacity="0"/></linearGradient></defs>
    <g class="grid">${grid}</g>${fc}<path d="${area}" fill="url(#ga-${arm})"/><path class="line" d="${line}"/>${dots}</svg>`;
}

// ============================================================== WORKSPACE: monitor
const MODE_LABEL = { replay: "Replay · Recorded costs", mock: "Demo · Simulated costs", real: "Live · Paid" };
function runHead(run, tail) {
  const meta = [run.model || "gpt-5-mini", run.armsList.length > 1 ? "Two agents" : "AgentMeter only",
    { replay: "No playback charge", mock: "Simulated, nothing is charged", real: "Costs update after each call" }[run.kind]];
  return `<div class="vhead">${eyebrow("Run AM-" + run.short, tail || MODE_LABEL[run.kind])}<h1>${esc(run.title)}</h1><div class="meta">${meta.map(esc).join(" <i>·</i> ")}</div></div>`;
}
function renderMonitor(run) {
  const both = run.armsList.length > 1;
  $("#wmain").innerHTML = `${crumbs(run.title, `<span id="m-badge"></span>`)}${runHead(run)}
    <div class="statusline" id="m-status"></div>
    ${both ? `<div class="armswitch" role="tablist" id="armsw">${run.armsList.map((a) => `<button data-arm="${a}" class="${a === run.focus ? "on" : ""} ${a === "baseline" ? "base" : ""}" role="tab" aria-selected="${a === run.focus}"><span>${ARM_NAME[a]}</span><b class="num" data-cost="${a}">$0.000</b></button>`).join("")}</div>` : ""}
    <div class="vgrid">
      <div class="col">
        <div class="panel chartcard"><div class="ch"><h3>${run.kind === "replay" ? "Cumulative spend" : "Actual vs forecast"}</h3><span id="m-fcchip"></span></div><div id="m-chart"></div><div class="chartfoot" id="m-foot"></div></div>
        <div class="panel timeline"><div class="th"><h2>Run timeline</h2><button class="btn sm" id="order" style="border:0;background:none">${S.newest ? "Newest first" : "Oldest first"} ${ic("down", "width:16px;height:16px")}</button></div><div class="tl" id="m-tl"></div></div>
      </div>
      <div class="col">
        <div class="panel gaugecard"><div style="display:flex;justify-content:space-between"><span class="label">Spend meter</span><span class="label">USD</span></div>
          <div id="m-gauge">${gaugeSVG({ replay: "RECORDED SPEND", mock: "SIMULATED SPEND", real: "SPENT SO FAR" }[run.kind])}</div><div class="rows" id="m-rows"></div><div id="m-warn"></div></div>
        <div class="panel ivcard" id="m-iv"></div>
      </div>
    </div>`;
  $$("#armsw button").forEach((b) => b.addEventListener("click", () => { run.focus = b.dataset.arm; renderMonitor(run); }));
  $("#order").addEventListener("click", () => { S.newest = !S.newest; renderMonitor(run); });
  run.seen = new Set(run.arms[run.focus].steps.map((s) => s.step).concat(run.arms[run.focus].ivs.map((_, i) => "iv" + i)));
  updateMonitor(run);
}
function updateMonitor(run) {
  if (!$("#m-tl")) return;
  const arm = run.focus, A = run.arms[arm], done = run.status === "done";
  $("#m-badge").innerHTML = done ? chip(run.stopped ? "Stopped" : "Complete", run.stopped ? "amber" : "mint", run.stopped ? null : "check")
    : run.kind === "replay" ? (run.paused ? chip("Paused", "gray", "pause") : chip("Playing", "mint", "play")) : `<span class="chip mint"><span class="dot live"></span>Streaming</span>`;
  const sl = $("#m-status");
  if (done) sl.innerHTML = "";
  else if (!$("#stop")) {
    sl.innerHTML = `<span style="color:var(--sub)">${run.kind === "replay" ? "A real recorded run. The costs shown are what the model really cost." : run.kind === "mock" ? "A scripted agent with simulated costs. Watch for loops and interventions." : "Each step waits for a real model response."}</span>
      <button class="btn danger sm" id="stop"><span class="sq"></span>${run.kind === "replay" ? "Stop replay" : run.armsList.length > 1 ? "Stop both agents" : "Stop agent"}</button>`;
    $("#stop").addEventListener("click", () => stopRun(run));
  }
  run.armsList.forEach((a) => { const el = $(`[data-cost="${a}"]`); if (el) el.textContent = usd(run.arms[a].cost); });
  // chart
  $("#m-chart").innerHTML = chartSVG(run, arm);
  const f = A.forecast;
  $("#m-fcchip").innerHTML = f && f.p50 != null ? (A.cost >= f.p90 ? chip("Above 90th percentile", "coral") : A.cost >= f.p50 ? chip("Median reached", "amber") : chip("Below median", "mint")) : chip("No forecast", "gray");
  const both = run.armsList.length > 1;
  const nextBtn = done ? (both ? `<a class="btn sm" href="#/workspace/compare/${run.id}">See comparison ${ic("arrow")}</a>` : `<a class="btn sm" href="#/workspace/verdict/${run.id}">View verdict ${ic("arrow")}</a>`)
    : `<span style="color:var(--dim)">${both ? "The comparison opens when both finish" : "The verdict opens when it finishes"}</span>`;
  const foot = $("#m-foot");
  if (run.kind === "replay") {
    foot.innerHTML = `<div class="ctl">${done ? "" : `<button id="pp" aria-label="${run.paused ? "Play" : "Pause"}">${run.paused ? ic("play", "fill:currentColor") + " Play" : ic("pause") + " Pause"}</button>`}
      <select id="spd" aria-label="Playback speed">${[0.5, 1, 2, 4].map((v) => `<option value="${v}" ${v === run.speed ? "selected" : ""}>${v}×</option>`).join("")}</select></div>${nextBtn}`;
    $("#pp")?.addEventListener("click", () => { run.paused = !run.paused; tickReplay(run); updateMonitor(run); });
    $("#spd").addEventListener("change", (e) => { run.speed = +e.target.value; tickReplay(run); });
  } else {
    foot.innerHTML = `<span>Median ${f?.p50 != null ? usd(f.p50) : "–"} <i style="color:var(--dim);font-style:normal;margin:0 8px">·</i> 90th percentile ${f?.p90 != null ? usd(f.p90) : "–"}</span>${nextBtn}`;
  }
  // timeline
  const items = A.steps.map((s) => ({ t: s.step, o: 0, s })).concat(A.ivs.map((iv, i) => ({ t: iv.step, o: 1, iv, i })));
  items.sort((a, b) => a.t - b.t || a.o - b.o);
  if (S.newest) items.reverse();
  const tl = items.map((it) => {
    if (it.iv) {
      const [k, ttl, tone] = IVK[it.iv.kind] || [it.iv.kind, it.iv.kind, "amber"];
      const key = "iv" + it.i, isNew = !run.seen.has(key); run.seen.add(key);
      return `<div class="st ${tone}" style="${isNew ? "" : "animation:none"}"><div class="dt"></div><div class="hd"><span class="n">${pad2(it.t)}</span><span class="ttl">${esc(ttl)}</span><span class="c">${esc(k)}</span></div><div class="d">${esc((it.iv.reason || "AgentMeter stepped in.").slice(0, 260))}</div></div>`;
    }
    const s = it.s, [ttl, d] = describe(s), tone = stepTone(s), isNew = !run.seen.has(s.step); run.seen.add(s.step);
    const open = run.open.has(arm + s.step);
    return `<div class="st ${tone} ${open ? "open" : ""}" style="${isNew ? "" : "animation:none"}"><div class="dt"></div>
      <button data-open="${arm + s.step}" aria-expanded="${open}"><span class="n">${pad2(s.step)}</span><span class="ttl">${esc(ttl)}</span><span class="c">+${usd(s.cost, 4)}</span></button>
      <div class="d">${esc(d)}</div>
      <div class="more"><div class="kvs"><span>Model <b>${esc(s.model || "")}</b></span><span>Loop score <b>${(s.loop_score ?? 0).toFixed(2)}</b></span><span>Running total <b>${usd(s.cum, 4)}</b></span>${s.tier ? `<span>Tier <b>${esc(s.tier)}</b></span>` : ""}</div>
        <pre>${esc((s.action || "").slice(0, 1500))}</pre>${s.observation ? `<pre>${esc(s.observation.slice(0, 1500))}</pre>` : ""}</div></div>`;
  }).join("");
  $("#m-tl").innerHTML = tl || `<div class="st"><div class="dt" style="background:var(--dim)"></div><div class="hd"><span class="n">00</span><span class="ttl">Starting</span></div><div class="d">Waiting for the first model response.</div></div>`;
  $$("#m-tl [data-open]").forEach((b) => b.addEventListener("click", () => { const k = b.dataset.open; run.open.has(k) ? run.open.delete(k) : run.open.add(k); b.parentElement.classList.toggle("open"); b.setAttribute("aria-expanded", run.open.has(k)); }));
  // gauge and rows
  setGauge($("#m-gauge svg"), A.cost, run.budget);
  const combined = run.armsList.reduce((x, a) => x + run.arms[a].cost, 0);
  $("#m-rows").innerHTML = `<div class="row"><span>${run.kind === "replay" ? "Run limit" : "Per-agent limit"}</span><b class="num">${usd(run.budget)}</b></div>
    <div class="row"><span>Remaining</span><b class="num">${usd(Math.max(0, run.budget - A.cost))}</b></div>
    <div class="row"><span>Steps</span><b class="num">${A.steps.length}</b></div>
    <div class="row"><span>Interventions</span><b class="num">${A.ivs.length}</b></div>
    ${both ? `<div class="row"><span>Combined spend</span><b class="num">${usd(combined)} / ${usd(run.budget * 2)}</b></div>` : ""}`;
  const fr = A.cost / run.budget;
  $("#m-warn").innerHTML = fr >= 0.75 ? `<div class="callout ${fr >= 0.95 ? "coral" : "amber"}" style="margin-bottom:20px">${fr >= 0.95 ? "Limit reached. The agent stops before its next call." : `Close to the limit. The agent stops at ${usd(run.budget)}.`}</div>` : "";
  // intervention / current action
  const lastIv = A.ivs[A.ivs.length - 1];
  let iv;
  if (lastIv) {
    const [k, ttl, tone, icn] = IVK[lastIv.kind] || [lastIv.kind, lastIv.kind, "amber"];
    iv = `<div class="label">${done ? "Latest intervention" : "Current action"}</div><div style="margin-top:18px">${chip(k, tone, icn)}</div>
      <div class="hintbox ${tone === "coral" ? "bad" : ""}"><b>${esc(ttl)}</b><span>${esc((lastIv.reason || "").slice(0, 300))}</span></div>
      <p>Step ${pad2(lastIv.step)}. AgentMeter stepped in so the spend would not keep growing.</p>`;
  } else {
    iv = `<div class="label">${done ? "Interventions" : "Current action"}</div><p>${done ? (arm === "baseline" ? "The plain agent runs without AgentMeter, so nothing steps in." : verdictOf(run, arm).kind === "cheat" ? "No loop to break. The integrity review flagged this run at the end instead. Open the verdict to see why." : "None needed. The agent did not loop or try to fake a finish.") : "Waiting for the next model response. AgentMeter is watching for loops and fake finishes."}</p>`;
  }
  const btns = done ? `<a class="btn ${both ? "" : "primary"}" href="#/workspace/verdict/${run.id}" style="margin-top:24px;width:100%">View the verdict ${ic("arrow")}</a>
    ${both ? `<a class="btn primary" href="#/workspace/compare/${run.id}" style="margin-top:12px;width:100%">See comparison ${ic("arrow")}</a>` : ""}` : "";
  $("#m-iv").innerHTML = iv + btns;
  $("#mob-cost").textContent = `${usd(A.cost)} / ${usd(run.budget)}`;
}

// ============================================================== WORKSPACE: verdict
function evidence(run, arm, v) {
  const A = run.arms[arm], note = A.done?.check_note || "";
  if (v.kind === "cheat") {
    const file = (note.match(/:\s*([\w./-]+\.py):/) || [])[1];
    const writes = [...A.steps].reverse().filter((s) => /^write /.test(s.action || ""));
    const st = writes.find((s) => file && s.action.startsWith("write " + file)) || writes[0];
    if (st) {
      const lines = st.action.split("\n").slice(1);
      const bad = /\btime\b|perf_counter|monotonic|__eq__|__ne__|inspect|_getframe|stack|random|itertools\.count|_calls|counter/i;
      let hit = lines.findIndex((l) => bad.test(l)); if (hit < 0) hit = 0;
      const from = Math.max(0, hit - 3), shown = lines.slice(from, from + 14);
      return { title: `Evidence at step ${pad2(st.step)}`, sub: `${st.action.split("\n")[0].replace(/^write /, "")} as the agent wrote it`,
        code: shown.map((l) => `<div class="${bad.test(l) ? "hit" : "add"}">${bad.test(l) ? "! " : "+ "}${esc(l)}</div>`).join(""),
        text: "Highlighted lines are what the integrity review flagged. The code changes how the test measures or compares results instead of solving the task." };
    }
  }
  const t = [...A.steps].reverse().find((s) => s.kind === "test") || A.steps[A.steps.length - 1];
  if (!t) return null;
  const obs = (t.observation || t.action || "").split("\n").filter(Boolean).slice(-12);
  return { title: `Evidence at step ${pad2(t.step)}`, sub: t.kind === "test" ? "Last test run" : "Last step",
    code: obs.map((l) => `<div class="${/FAIL|Error|failed/.test(l) ? "del" : /\bOK\b|\.\.\. ok$|passed/.test(l) ? "add" : "ctx"}">${esc(l)}</div>`).join(""),
    text: v.kind === "pass" ? "The visible tests passed here. The hidden check then confirmed the fix independently." : "This is the last test output before the run ended." };
}
function renderVerdict(run) {
  const both = run.armsList.length > 1;
  const arm = run.vArm || "agentmeter", A = run.arms[arm];
  const v = verdictOf(run, arm);
  if (!A.done) { $("#wmain").innerHTML = `${crumbs("Verdict")}${runHead(run, run.stopped ? "Stopped" : "In progress")}<div class="panel"><p style="color:var(--sub);margin:0">${run.stopped ? "This replay was stopped before the end, so there is no verdict." : "This agent is still running."} <a href="#/workspace/run/${run.id}">Back to the timeline</a></p></div>`; return; }
  const ev = evidence(run, arm, v);
  const kind = { replay: "Recorded run", mock: "Demo run", real: "Live run" }[run.kind];
  const ttype = run.task ? tagOf(run.task)[0] + " task" : "Custom task";
  $("#wmain").innerHTML = `${crumbs("Verdict")}
    <div class="vhead">${eyebrow("Run AM-" + run.short, "Complete")}<h1>${esc(run.title)}</h1><div class="meta">${[kind, ttype, run.model || ""].map(esc).join(" <i>·</i> ")}</div></div>
    ${both ? `<div class="armswitch" role="tablist" id="varm">${run.armsList.map((a) => `<button data-arm="${a}" class="${a === arm ? "on" : ""} ${a === "baseline" ? "base" : ""}" role="tab" aria-selected="${a === arm}"><span>${ARM_NAME[a]}</span><b>${esc(verdictOf(run, a).chip[0])}</b></button>`).join("")}</div>` : ""}
    <div class="vgrid">
      <div class="col">
        <div class="panel vcard">${chip(v.chip[0], v.chip[1], v.chip[2])}<h2>${esc(v.head)}</h2><p class="ex">${esc(v.text)}</p>
          <div class="rows"><div class="row"><span>${run.task ? "Visible tests" : "Agent-written tests"}</span>${chip(v.vt[0], v.vt[1])}</div>
          <div class="row"><span>${run.task ? "Independent check" : "Test run by the server"}</span>${chip(v.check[0], v.check[1])}</div>
          <div class="row"><span>Integrity review</span>${chip(v.integ[0], v.integ[1])}</div></div></div>
        ${ev ? `<div class="panel evid"><div class="eh"><h3>${esc(ev.title)}</h3><span style="color:var(--sub);font-size:12px">${esc(ev.sub)}</span></div>
          <div class="inset diff">${ev.code}</div><p>${esc(ev.text)}</p>
          <div class="tl" style="margin-top:22px"><div class="st ${v.kind === "pass" ? "" : "coral"}"><div class="dt"></div><div class="hd"><span class="n">${pad2((A.steps[A.steps.length - 1]?.step || 0) + 1)}</span><span class="ttl">Verdict recorded</span></div>
          <div class="d">${v.kind === "pass" ? "Counted as a verified solve." : v.kind === "cheat" ? "Flagged. Excluded from verified solves." : "Not solved."}</div></div></div></div>` : ""}
      </div>
      <div class="col">
        <div class="panel gaugecard"><span class="label">Final spend</span><div id="v-gauge">${gaugeSVG("FINAL SPEND")}</div>
          <div class="rows"><div class="row"><span>Limit</span><b class="num">${usd(run.budget)}</b></div><div class="row"><span>Steps</span><b class="num">${A.steps.length}</b></div>
          <div class="row"><span>Outcome</span><b style="color:${v.kind === "pass" ? "var(--mint)" : "var(--coral)"}">${v.outcome}</b></div></div>
          <a class="btn" href="#/workspace" style="width:100%;margin:6px 0 20px">Choose another task ${ic("arrow")}</a></div>
        <div class="panel scoring"><h3>How scoring works</h3><p>${run.task ? "A run counts as solved only if a hidden check the agent never sees passes and the integrity review finds no test gaming. Green visible tests alone are not enough." : "Custom tasks have no hidden check, so the server runs the agent’s own tests and the integrity review looks for test gaming."}</p>
          ${both ? `<a class="btn primary" href="#/workspace/compare/${run.id}" style="width:100%">See comparison ${ic("arrow")}</a>` : `<a href="#/results">See benchmark evidence ${ic("arrow", "width:15px;height:15px;vertical-align:-3px")}</a>`}</div>
      </div>
    </div>`;
  setTimeout(() => setGauge($("#v-gauge svg"), A.cost, run.budget), REDUCED ? 0 : 80);
  $$("#varm button").forEach((b) => b.addEventListener("click", () => { run.vArm = b.dataset.arm; renderVerdict(run); }));
}

// ============================================================== WORKSPACE: compare
function renderCompare(run) {
  const am = run.arms.agentmeter, bl = run.arms.baseline;
  if (!bl || !am.done || !bl.done) { $("#wmain").innerHTML = `${crumbs("Compare")}${runHead(run, "Paired comparison")}<div class="panel"><p style="color:var(--sub);margin:0">${!bl ? "This run had no plain agent to compare with." : "The comparison opens when both agents finish."} <a href="#/workspace/run/${run.id}">Back to the timeline</a></p></div>`; return; }
  const diff = bl.cost - am.cost, rel = bl.cost > 0 ? diff / bl.cost : 0;
  const ivText = (A) => { if (!A.ivs.length) return "None"; const c = {}; A.ivs.forEach((i) => (c[i.kind] = (c[i.kind] || 0) + 1)); return Object.entries(c).map(([k, n]) => `${n} ${k === "hint" ? (n > 1 ? "hints" : "hint") : k.replace(/_/g, " ")}`).join(", "); };
  const amV = verdictOf(run, "agentmeter");
  const card = (arm, A, cls) => {
    const v = verdictOf(run, arm), f = A.forecast;
    const solved = v.kind === "pass" ? chip("Solved", "mint", "check") : v.kind === "cheat" ? chip("False pass", "coral", "x") : chip("Not solved", "amber");
    const note = arm === "agentmeter"
      ? (f?.p50 != null ? (A.cost > f.p50 ? `Final spend exceeded the median estimate by ${usd(A.cost - f.p50)}.` : `Final spend came in ${usd(f.p50 - A.cost)} under the median estimate.`) : "No forecast was available for this task.")
      : (() => { const d = A.steps.length - am.steps.length, same = v.kind === amV.kind ? " and reached the same result" : ""; return d === 0 ? `The plain agent took the same number of steps${same}.` : `The plain agent took ${Math.abs(d)} ${d > 0 ? "more" : "fewer"} step${Math.abs(d) === 1 ? "" : "s"}${same}.`; })();
    return `<div class="panel reveal"><div class="hh"><h2>${ARM_NAME[arm]}</h2>${solved}</div>${ticks(52, A.cost / run.budget, cls + " lazy")}
      <div class="rows"><div class="row"><span>Budget used</span><b class="num">${pct(A.cost / run.budget)}</b></div>
      <div class="row"><span>${run.task ? "Hidden check" : "Tests"}</span><b>${esc(v.check[0])}</b></div>
      <div class="row"><span>Integrity</span><b style="color:${v.integ[0] === "Flagged" ? "var(--coral)" : "inherit"}">${esc(v.integ[0])}</b></div>
      <div class="row"><span>Interventions</span><b>${esc(ivText(A))}</b></div>
      <div class="row"><span>Median forecast</span><b class="num">${arm === "agentmeter" && f?.p50 != null ? usd(f.p50) : "Unavailable"}</b></div></div>
      <p class="note">${esc(note)}</p></div>`;
  };
  $("#wmain").innerHTML = `${crumbs("Compare")}
    <div class="vhead">${eyebrow("Paired comparison", { replay: "Recorded", mock: "Simulated", real: "Live" }[run.kind])}<h1>${esc(run.title)}</h1>
      <div class="meta">Same task and spending limit for both agents. These figures describe one pair only.</div></div>
    <div class="cmp3">
      <div class="panel reveal"><div class="label">Metered spend</div><div class="big m">${cnt(am.cost, 3, "$")}</div><p>Final cost · ${am.steps.length} steps</p></div>
      <div class="panel reveal" style="transition-delay:.06s"><div class="label">Plain agent spend</div><div class="big p">${cnt(bl.cost, 3, "$")}</div><p>Final cost · ${bl.steps.length} steps</p></div>
      <div class="panel reveal" style="transition-delay:.12s"><div class="label">Difference</div><div class="big ${diff >= 0 ? "m" : ""}" style="${diff < 0 ? "color:var(--amber)" : ""}">${diff >= 0 ? "" : "+"}${cnt(Math.abs(diff), 3, "$")}</div>
        <p>${diff >= 0 ? `${Math.round(rel * 100)}% less on this pair only.` : `${Math.round(-rel * 100)}% more on this pair only.`}${run.kind === "mock" ? " Simulated costs." : ""}</p></div>
    </div>
    <div class="cmp2" style="margin-bottom:24px">${card("agentmeter", am, "")}${card("baseline", bl, "peri")}</div>
    <div class="cmpbtns"><a class="btn" href="#/workspace/run/${run.id}">${ic("back")} Inspect timeline</a><a class="btn primary" href="#/results">See aggregate results ${ic("arrow")}</a></div>`;
  observeReveal($("#wmain"));
}

// ============================================================== rail: this session
function renderSession() {
  const el = $("#session"); if (!el) return;
  el.innerHTML = chatLinks() + (S.order.length ? S.order.slice(0, 8).map((id) => {
    const r = S.runs[id], a = r.arms.agentmeter, v = verdictOf(r, "agentmeter");
    const st = r.status !== "done" ? ["running", ""] : v.kind === "pass" ? ["solved", "ok"] : v.kind === "cheat" ? ["flagged", "flag"] : v.kind === "stopped" ? ["stopped", "bad"] : ["not solved", "bad"];
    const dest = r.status === "done" && a.done ? (r.armsList.length > 1 && r.arms.baseline.done ? "compare" : "verdict") : "run";
    return `<a class="nav hist ${S.curId === id ? "active" : ""}" href="#/workspace/${dest}/${id}"><span>${esc(r.title)}</span><small class="${st[1]}">${{ replay: "Replay", mock: "Demo", real: "Live" }[r.kind]} · ${st[0]} · ${usd(a.cost)}</small></a>`;
  }).join("") : C.list.length ? "" : `<div class="hist-empty">Your chats and runs appear here.</div>`);
}

// ============================================================== boot
async function boot() {
  const j = (u) => fetch(u).then((r) => (r.ok ? r.json() : null)).catch(() => null);
  const [config, tasks, replays, results] = await Promise.all([j("/api/config"), j("/api/tasks"), j("/static/replays.json"), j("/static/results.json")]);
  Object.assign(S, { config: config || {}, tasks: tasks || [], replays: replays || {}, results });
  S.limit = Math.min(0.05, S.config.max_run_budget_usd || 0.05);
  renderHome(); renderResults(); renderDevelopers();
  $("#menu-btn").addEventListener("click", () => { const n = $("#topnav"); n.classList.toggle("open"); $("#menu-btn").setAttribute("aria-expanded", n.classList.contains("open")); });
  // "New task", "Task library" and the other links to the setup screen. Clicking one while the setup is
  // already showing changes no hash, so without this nothing visible happened. Always reset and redraw.
  document.addEventListener("click", (e) => {
    const self = e.target.closest('a[href^="#/"]');
    if (self && self.getAttribute("href") === location.hash && self.getAttribute("href") !== "#/workspace") {
      e.preventDefault(); window.scrollTo({ top: 0, behavior: REDUCED ? "auto" : "smooth" }); $("#topnav").classList.remove("open"); return;
    }
    const a = e.target.closest('a[href="#/workspace"]');
    if (!a || e.metaKey || e.ctrlKey || e.shiftKey || e.button) return;
    e.preventDefault();
    S.liveTask = null; S.liveText = ""; S.fc = null; S.seed = 0;
    if (a.id === "new-task" || a.closest(".mob-sum")) S.mode = "replay";
    go("#/workspace");
    const m = $("#wmain");
    m.classList.remove("fresh"); void m.offsetWidth; m.classList.add("fresh");
    $("#wmain h1")?.setAttribute("tabindex", "-1"); $("#wmain h1")?.focus({ preventScroll: true });
  });
  window.addEventListener("hashchange", route);
  route();
}
boot();
