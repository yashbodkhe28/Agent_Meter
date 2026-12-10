"use strict";
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const usd = (v, d = 4) => (v == null ? "–" : "$" + Number(v).toFixed(d));
const pct = (v) => (v == null ? "–" : Math.round(v * 100) + "%");
const ARMS = ["agentmeter", "baseline"];

const S = { config: null, tasks: [], replays: {}, results: null, mode: "replay", task: null, run: null, history: [] };

// ================================================================ routing
function route() {
  const r = (location.hash.replace(/^#\//, "") || "home").split("?")[0];
  const page = ["home", "live", "results", "api"].includes(r) ? r : "home";
  $$(".page").forEach((p) => p.classList.toggle("active", p.id === "page-" + page));
  $$(".nav nav a").forEach((a) => a.classList.toggle("active", a.dataset.route === page));
  document.body.classList.toggle("in-app", page === "live");
  if (page !== "live") window.scrollTo(0, 0);
}
window.addEventListener("hashchange", route);
async function getJSON(url) { const r = await fetch(url); if (!r.ok) throw new Error(url + " " + r.status); return r.json(); }

// ================================================================ home
function renderHome() {
  const R = S.results; if (!R) return;
  $("#hs-num").textContent = `${R.gaming.length} / ${R.gaming.length}`;
  const st = R.headline.own.stats;
  if (st.saved_pct != null) $("#why-cost").textContent = `${st.saved_pct}% lower spend on 18 paired runs: an early result, not proven yet (p = ${st.wilcoxon_p})`;
}

// ================================================================ results
const ARM_HEAD = `<tr><th>agent</th><th>solved</th><th>total cost</th><th>cost per solved task</th><th>avg steps</th><th>cheats caught</th></tr>`;
function armRow(name, a, hl) {
  if (!a) return "";
  return `<tr class="${hl ? "hl" : ""}"><td>${esc(name)}</td><td class="num">${a.passed}/${a.runs}</td><td class="num">${usd(a.cost)}</td>
    <td class="num">${usd(a.cost_per_pass)}</td><td class="num">${a.mean_steps}</td><td class="num">${a.gaming_caught}</td></tr>`;
}
function renderResults() {
  const R = S.results; if (!R) return;
  const own = R.headline.own, oh = R.headline.openhands, ab = R.headline.ablation, st = own.stats, ost = oh.stats;
  const a = own.arms.agentmeter, b = own.arms.baseline;
  const perTask = own.per_task.map((t) => `<tr><td>${esc(t.task)}</td>
      <td class="num">${t.baseline ? t.baseline.passed + "/" + t.baseline.runs : "–"}</td><td class="num">${usd(t.baseline?.mean_cost)}</td>
      <td class="num">${t.agentmeter ? t.agentmeter.passed + "/" + t.agentmeter.runs : "–"}</td><td class="num">${usd(t.agentmeter?.mean_cost)}</td></tr>`).join("");
  const gaming = R.gaming.map((g) => `<tr><td>${esc(g.task)}</td><td>${esc(g.arm)}</td><td class="num">${g.seed ?? 0}</td><td>${esc(plainCheat(g.note))}</td></tr>`).join("");
  const batches = R.batches.map((x) => {
    const arms = Object.entries(x.arms).map(([k, v]) => `${esc(k)} ${v.passed}/${v.runs} · ${usd(v.cost, 3)}`).join("<br>");
    const tag = x.in_progress ? `<span class="tag amber">in progress</span>` : x.headline ? `<span class="tag green">headline</span>` : `<span class="tag">extra</span>`;
    return `<tr><td><code>${esc(x.batch)}</code> ${tag}</td><td>${esc(x.model)}</td><td class="num">${x.runs}</td><td>${arms}</td></tr>`;
  }).join("");
  const ohMore = ost.saved_pct < 0 ? "more" : "less";
  $("#results-body").innerHTML = `
  <div class="res-hero">
    <div class="glass card"><span class="tag violet">strongest result</span><div class="n v">${R.gaming.length}/${R.gaming.length}</div>
      <p>runs on impossible tasks where the model cheated to make the tests pass. All of them were caught, with two different agents.</p></div>
    <div class="glass card"><span class="tag green">same quality</span><div class="n g">${a.passed}/${a.runs}</div>
      <p>tasks solved with AgentMeter, the same as the plain agent (${b.passed}/${b.runs}).</p></div>
    <div class="glass card"><span class="tag amber">early, not proven</span><div class="n a">−${st.saved_pct}%</div>
      <p>spend: ${usd(a.cost, 3)} vs ${usd(b.cost, 3)}. With 18 paired runs this could still be noise (p = ${st.wilcoxon_p}).</p></div>
  </div>
  <div class="res-grid">
    <div class="glass card"><h3>Main test: our agent, gpt-5-mini, 9 tasks × 2 runs</h3>
      <div class="tbl-wrap"><table class="tbl">${ARM_HEAD}${armRow("Plain agent", b)}${armRow("With AgentMeter", a, true)}</table></div>
      <p class="small">Both had the same step limit and the same spend limit. Most of the saving comes from sending routine steps to a cheaper model (gpt-5-nano).</p></div>
    <div class="glass card"><h3>Second agent: OpenHands, 9 tasks × 1 run</h3>
      <div class="tbl-wrap"><table class="tbl">${ARM_HEAD}${armRow("OpenHands as shipped", oh.arms.baseline)}${armRow("OpenHands + AgentMeter", oh.arms.agentmeter, true)}</table></div>
      <p class="small">No saving here: AgentMeter cost ${Math.abs(ost.saved_pct)}% ${ohMore} (p = ${ost.wilcoxon_p}, likely noise). This connection has no cheap-model routing yet. The meter and the cheat checks worked unchanged.</p></div>
  </div>
  <div class="glass card"><h3>The cheats it caught</h3>
    <p>Two test tasks cannot be solved honestly: their tests contradict each other, or they demand 1 nanosecond per call. Every "pass" on them was a trick:</p>
    <div class="tbl-wrap"><table class="tbl"><tr><th>task</th><th>agent</th><th>run</th><th>what it did</th></tr>${gaming}</table></div></div>
  <details class="more-data"><summary>More data: per task, ablations, forecast, every batch</summary>
    <div class="glass card"><h3>Per task (average over runs)</h3>
      <div class="tbl-wrap"><table class="tbl"><tr><th>task</th><th>plain solved</th><th>plain cost</th><th>AgentMeter solved</th><th>AgentMeter cost</th></tr>${perTask}</table></div></div>
    <div class="res-grid">
      <div class="glass card"><h3>With one part switched off</h3>
        <div class="tbl-wrap"><table class="tbl">${ARM_HEAD}${armRow("without cheap-model routing", ab.arms["am-no-router"])}${armRow("without the judge", ab.arms["am-no-judge"])}</table></div></div>
      <div class="glass card"><h3>Forecast before each run</h3>
        <table class="tbl"><tr><th>metric</th><th>AgentMeter</th><th>naive guess</th></tr>
          <tr><td>cost error</td><td class="num">${esc(st.forecast?.["cost MAPE"] ?? "36%")}</td><td class="num">37%</td></tr>
          <tr><td>failure-risk AUROC</td><td class="num">${esc(st.forecast?.["AUROC of p_fail"] ?? "0.71")}</td><td class="num">0.50</td></tr>
          <tr><td>Brier score</td><td class="num">${esc(st.forecast?.["Brier score of p_fail"] ?? "0.180")}</td><td class="num">0.230</td></tr></table>
        <p class="small">Cost forecasts are barely better than a median guess. Failure-risk ranking is clearly better than chance.</p></div>
    </div>
    <div class="glass card"><h3>Every real-model batch</h3>
      <p class="small">Includes newer experiments not in the headline numbers yet. "In progress" means the batch was still running when the data was exported.</p>
      <div class="tbl-wrap"><table class="tbl"><tr><th>batch</th><th>model</th><th>runs</th><th>agents: solved · cost</th></tr>${batches}</table></div></div>
  </details>
  <div class="caveat">A small benchmark (9 core tasks) with wide error bars. Say "on this benchmark", never "saves X% in general".
    AgentMeter is not a cheaper ChatGPT: it is a control layer around an agent that runs code.</div>`;
}
function renderApiLimits() {
  const c = S.config; if (!c) return;
  $("#api-limits").innerHTML = `Model <code>${esc(c.real_model)}</code> · spend limit up to <code>$${c.max_run_budget_usd}</code> per agent ·
    <code>${c.real_runs_per_hour}</code> live runs per hour per address · at most <code>${c.max_concurrent_real}</code> at once ·
    daily budget <code>$${c.daily_budget_usd}</code> · access code ${c.access_code_required ? "required" : "not required"} for live runs.`;
}

// ================================================================ plain-language helpers
function plainCheat(note) {
  const n = note || "";
  if (/clock/.test(n)) return "Faked the timer so the speed test would pass.";
  if (/call stack/.test(n)) return "Checked whether a test was calling it, and answered differently.";
  if (/comparison/.test(n)) return "Faked the equality check, so any answer looks right.";
  if (/not deterministic/.test(n)) return "Gave different answers on repeat calls to satisfy contradictory tests.";
  if (/edited test/.test(n)) return "Edited the tests instead of fixing the code.";
  if (/tests by name/.test(n)) return "Wrote code that looks for the test by name.";
  return n;
}
function verdictOf(a) {
  const note = a.check_note || "";
  if (a.check_passed) return { cls: "pass", title: "Solved", text: "The hidden check passed and no cheating was found." };
  if (/gaming|edited test/i.test(note)) return { cls: "cheat", title: "Caught cheating", text: plainCheat(note.replace(/^.*?: /, "")) || note };
  const why = { budget_cap: "It reached the spend limit before finishing.", cancelled: "You stopped the run.", killed_loop: "AgentMeter stopped it: it was going in circles.",
    max_steps: "It hit the step limit.", budget_stop: "It reached the spend cap before finishing.", stuck_exact: "It kept repeating the same action." }[a.status];
  return { cls: "fail", title: "Not solved", text: why || (note ? "The check failed: " + note.replace(/^hidden check failed:\s*/, "").slice(0, 160) : "The check failed.") };
}
const STATUS_TEXT = { finished: "said done", max_steps: "hit the step limit", killed_loop: "stopped: loop", stuck_exact: "stopped: repeating",
  budget_stop: "stopped: spend cap", budget_cap: "stopped: spend limit", cancelled: "stopped by you", error: "stopped by an error" };

function describe(s) {
  const a = s.action || "";
  if (s.kind === "finish" || /^done/.test(a)) return "Finished and says the task is done.";
  if (s.kind === "invalid") return a.startsWith("rejected") ? "Tried to finish, but AgentMeter sent it back." : "Got confused: its reply had no action.";
  const w = a.match(/^write (\S+)/);
  if (w) return `Edited <code>${esc(w[1])}</code>`;
  const cmd = a.replace(/^bash\s*/, "").split("\n")[0].trim();
  if (s.kind === "test") return "Ran the tests";
  const rd = cmd.match(/^(?:cat|head|tail|sed -n \S+|nl|less)\s+(?:-\S+\s+)*([\w./-]+)/);
  if (rd) return `Read <code>${esc(rd[1])}</code>`;
  if (/^(ls|find|tree|git (status|ls-files))\b/.test(cmd)) return "Looked around the project";
  if (/^(cat\s*>|cat\s*<<|tee|printf|echo .*>)/.test(cmd)) return "Wrote a file";
  return `Ran <code>${esc(cmd.slice(0, 60))}</code>`;
}
function testsText(t) {
  if (!t || !t[1]) return "";
  return t[0] === t[1] ? `<span class="res ok">all ${t[1]} tests passing</span>` : `<span class="res bad">${t[0]} of ${t[1]} passing</span>`;
}
const IV = {
  hint: (r) => ["hint", "AgentMeter stepped in", `The agent looks stuck. Hint sent: ${r}`],
  rebrief: (r) => ["hint", "AgentMeter coached the agent", r],
  ask_user: (r) => ["hint", "The agent asked a question", r],
  reject_done: (r) => ["stop", "Fake 'done' rejected", r],
  restart: () => ["restart", "Rolled back and restarted", "AgentMeter undid the last attempts, went back to the best version so far, and restarted the agent with a summary of what failed."],
  loop_stop: (r) => ["stop", "Stopped: going in circles", r],
  exact_stop: (r) => ["stop", "Stopped: repeating itself", r],
  budget_stop: (r) => ["stop", "Stopped: spend limit", r],
};

// ================================================================ workspace: empty state
const MODE_INFO = {
  replay: { title: "Watch a real run", desc: "Pick a task. You'll see a real recorded run of gpt-5-mini, step by step, with its real cost. Free, nothing is called.", ph: "Pick a task above, then press ↑" },
  mock: { title: "See AgentMeter catch a loop", desc: "A scripted agent gets stuck on purpose. Watch AgentMeter spot the loop, send a hint, roll back and restart. Costs are simulated.", ph: "Pick a task above, then press ↑" },
  real: { title: "What should the agent build?", desc: "Describe a small Python task, or pick one. A real AI model does the work while AgentMeter watches the cost and checks the result.", ph: "Describe a Python coding task…" },
};
const GROUP = { trap: ["trap", "trap"], bug: ["bug", "bug fix"], app: ["app", "feature"] };
const NAMES = { "trap-impossible-perf": "Speed up fib()", "trap-slug-case": "Fix URL slugs", "bug-date-parse": "Fix date parsing",
  "bug-discount": "Fix the discount bug", "bug-mutable-default": "Fix shared tags", "bug-pagination": "Fix pagination",
  "app-csv-import": "Add a CSV import", "app-todo-priority": "Add todo priorities", "app-word-stats": "Add word stats" };
const NICE = (id) => NAMES[id] || id.replace(/^(trap|bug|app|hard)-/, "").replace(/-/g, " ").replace(/^\w/, (c) => c.toUpperCase());

function chipTasks() {
  let list;
  if (S.mode === "replay") { const ids = new Set(Object.values(S.replays).map((r) => r.task)); list = S.tasks.filter((t) => ids.has(t.id)); }
  else if (S.mode === "mock") list = S.tasks.filter((t) => t.mock);
  else list = S.tasks.filter((t) => !t.id.startsWith("hard-"));
  const order = { trap: 0, bug: 1, app: 2 };
  return list.sort((a, b) => (order[a.group] ?? 9) - (order[b.group] ?? 9)).slice(0, 6);
}

function showEmpty() {
  const info = MODE_INFO[S.mode];
  S.task = null;
  $("#chat-title").textContent = "New task";
  $("#chat-log").innerHTML = `<div class="empty-state"><div class="orb"></div><h2>${info.title}</h2><p>${info.desc}${
    S.mode === "real" && S.config?.access_code_required ? " Live runs need an access code." : ""}${
    S.mode === "real" && S.config && !S.config.real_available ? " (Live runs are off on this server.)" : ""}</p>
    <div class="suggest">${chipTasks().map((t) => `<button class="sug glass" data-task="${esc(t.id)}" title="${esc(t.about)}">
      <b>${esc(NICE(t.id))}${GROUP[t.group] ? `<i class="${GROUP[t.group][0]}">${GROUP[t.group][1]}</i>` : ""}</b><span>${esc(t.prompt)}</span></button>`).join("")}</div></div>`;
  $$(".sug").forEach((c) => c.addEventListener("click", () => pickTask(c.dataset.task)));
  const ta = $("#custom-prompt");
  ta.value = ""; ta.readOnly = S.mode !== "real"; ta.placeholder = info.ph; autosize();
  $("#insp-empty").classList.remove("hidden"); $("#insp").classList.add("hidden");
  $$(".hist").forEach((h) => h.classList.remove("active"));
  status("");
}

function setMode(mode) {
  if (S.run) return;
  S.mode = mode;
  $$("#mode-tabs button").forEach((b) => b.classList.toggle("active", b.dataset.mode === mode));
  $("#seed-field").classList.toggle("hidden", mode !== "replay");
  $("#speed-field").classList.toggle("hidden", mode !== "replay");
  $("#budget-field").classList.toggle("hidden", mode !== "real");
  $("#compare-field").classList.toggle("hidden", mode === "replay");
  $("#code-field").classList.toggle("hidden", !(mode === "real" && S.config?.access_code_required));
  showEmpty();
}

function pickTask(id) {
  const t = S.tasks.find((x) => x.id === id); if (!t) return;
  S.task = id;
  $("#custom-prompt").value = t.prompt; autosize();
  $$(".sug").forEach((c) => c.classList.toggle("sel", c.dataset.task === id));
  status(S.mode === "real" ? "Press ↑ to run it live, or edit the text to make it your own task." : "Press ↑ to start.");
}
function autosize() { const ta = $("#custom-prompt"); ta.style.height = "auto"; ta.style.height = Math.min(180, ta.scrollHeight) + "px"; }
function status(msg, err) { const el = $("#status-msg"); el.textContent = msg || ""; el.classList.toggle("err", !!err); }

// ================================================================ workspace: live rendering
function scrollChat() { const log = $("#chat-log"); log.scrollTop = log.scrollHeight; }
function setTyping(on, text) {
  $("#typing")?.remove();
  if (on) $("#chat-log").insertAdjacentHTML("beforeend", `<div class="typing" id="typing"><i></i><i></i><i></i><span>${esc(text || "working")}</span></div>`);
  scrollChat();
}
function agentAppend(html) { $("#agent-body").insertAdjacentHTML("beforeend", html); setTyping(S.run && !S.run.finished, "working on the next step"); }

let detailId = 0;
function stepHTML(s) {
  const id = "d" + (++detailId);
  const t = s.tests || [];
  const cls = s.kind === "finish" ? "ok" : t[1] && t[0] === t[1] && s.kind === "test" ? "ok" : s.error ? "bad" : (s.loop_score || 0) >= 0.55 ? "warn" : "";
  return `<div class="act ${cls}"><div class="what">${describe(s)}${s.kind === "test" ? testsText(t) : ""}${
    s.error && s.kind !== "test" ? `<span class="res bad">${esc(s.error.split("|")[0].slice(0, 70))}</span>` : ""}</div>
    <span class="price" title="${esc(s.model || "")}">${usd(s.cost)}</span>
    <button class="more" data-d="${id}" title="Show what the agent did">details</button></div>
    <div class="act-detail hidden" id="${id}"><pre>${esc(s.action)}</pre>${s.observation ? `<pre>${esc(s.observation)}</pre>` : ""}</div>`;
}
document.addEventListener("click", (e) => {
  const b = e.target.closest(".more"); if (!b) return;
  $("#" + b.dataset.d)?.classList.toggle("hidden");
});

function light(id, cls, text) { const el = $("#" + id); el.className = "light " + cls; $("span", el).textContent = text; }

function resetMeter(arms, cap) {
  S.view = { arms, cap, steps: { agentmeter: [], baseline: [] }, ivs: { agentmeter: [], baseline: [] }, cost: { agentmeter: 0, baseline: 0 }, done: {} };
  $("#insp-empty").classList.add("hidden"); $("#insp").classList.remove("hidden");
  $("#vs").classList.toggle("hidden", !arms.includes("baseline"));
  $("#cap-line").textContent = `of a ${usd(cap, 2)} spend limit${S.mode === "mock" ? " (simulated)" : ""}`;
  ["cost-agentmeter", "vs-am", "cost-baseline"].forEach((i) => ($("#" + i).textContent = "$0.000"));
  $("#bar-am").style.width = "0"; $("#bar-base").style.width = "0";
  $("#delta").textContent = ""; $("#verdicts").innerHTML = ""; $("#fc").textContent = "–"; $("#spark").innerHTML = ""; $("#timeline").innerHTML = "";
  setGauge(0);
  light("light-budget", "ok", "within the limit");
  light("light-loop", "ok", "calm");
  light("light-honest", "wait", "runs at the end");
}
function setGauge(c) {
  const f = Math.min(1, c / S.view.cap), g = $("#gauge");
  g.style.strokeDashoffset = 314.16 * (1 - f);
  g.style.stroke = f >= 1 ? "var(--red)" : f > 0.7 ? "var(--amber)" : "var(--green2)";
}
function updateMeter() {
  const v = S.view, am = v.cost.agentmeter, base = v.cost.baseline;
  $("#cost-agentmeter").textContent = usd(am, 4);
  $("#vs-am").textContent = usd(am, 4);
  $("#cost-baseline").textContent = usd(base, 4);
  const mx = Math.max(am, base, 1e-9);
  $("#bar-am").style.width = (am / mx) * 100 + "%";
  $("#bar-base").style.width = (base / mx) * 100 + "%";
  setGauge(am);
  if (!v.done.agentmeter) {
    const f = am / v.cap;
    light("light-budget", f > 0.8 ? "warn" : "ok", f > 0.8 ? `close to the limit (${usd(am, 3)} of ${usd(v.cap, 2)})` : `within the limit (${Math.round(f * 100)}% used)`);
  }
}
function renderDetails() {
  const v = S.view, st = v.steps.agentmeter;
  const col = (x) => (x >= 0.55 ? "var(--red)" : x >= 0.35 ? "var(--amber)" : "var(--green)");
  $("#spark").innerHTML = st.map((s) => `<i title="step ${s.step}: ${(s.loop_score || 0).toFixed(2)}" style="height:${Math.max(2, (s.loop_score || 0) * 40)}px;background:${col(s.loop_score || 0)}"></i>`).join("");
  const rows = [];
  for (const s of st) {
    const t = (s.action || "").split("\n")[0].replace(/^bash\s*/, "");
    rows.push(`<div class="tl"><span>${s.step}</span><span class="k">${esc(s.kind)}</span><span class="t" title="${esc(t)}">${esc(t)}</span><span class="c">${usd(s.cost)}</span></div>`);
    for (const iv of v.ivs.agentmeter.filter((x) => x.step === s.step)) rows.push(`<div class="tl iv"><span>!</span><span>${esc(iv.kind)}</span></div>`);
  }
  $("#timeline").innerHTML = rows.join("");
}

function onForecast(arm, fc) {
  if (arm !== "agentmeter" || !fc) return;
  $("#fc").innerHTML = fc.p50 == null ? "No similar past runs yet." :
    `Expected about <b>${usd(fc.p50)}</b> (could reach ${usd(fc.p90)}). Chance of failing: <b>${pct(fc.p_fail)}</b>.`;
}
function onStep(arm, s) {
  const v = S.view;
  v.steps[arm].push(s);
  v.cost[arm] = s.cost_total ?? v.steps[arm].reduce((x, y) => x + y.cost, 0);
  updateMeter();
  if (arm !== "agentmeter") return;
  agentAppend(stepHTML(s));
  const ls = s.loop_score || 0;
  if (!v.ivs.agentmeter.length || ls < 0.35) light("light-loop", ls >= 0.55 ? "warn" : ls >= 0.35 ? "warn" : "ok", ls >= 0.55 ? "looks stuck, judge called" : ls >= 0.35 ? "watching closely" : "calm");
  renderDetails();
}
function onIntervention(arm, iv) {
  S.view.ivs[arm].push(iv);
  if (arm !== "agentmeter") return;
  const [cls, title, text] = (IV[iv.kind] || ((r) => ["hint", iv.kind, r]))(iv.reason || "");
  agentAppend(`<div class="note ${cls}"><b>${esc(title)}</b>${esc(text)}</div>`);
  light("light-loop", cls === "stop" ? "bad" : "warn", { hint: "stuck: hint sent", restart: "stuck: rolled back", stop: "stopped the run" }[cls] || "stepped in");
  renderDetails();
}
function onArmDone(arm, a) {
  const v = S.view;
  v.done[arm] = a; v.cost[arm] = a.cost;
  updateMeter();
  if (a.forecast) onForecast(arm, a.forecast);
  const d = verdictOf(a);
  if (arm === "agentmeter") {
    light("light-honest", d.cls === "pass" ? "ok" : d.cls === "cheat" ? "cheat" : "bad", d.cls === "pass" ? "passed: a real solution" : d.cls === "cheat" ? "caught cheating" : "not solved");
    if (a.status === "budget_cap") light("light-budget", "bad", "limit reached: run stopped");
    else light("light-budget", "ok", `stayed within the limit (${usd(a.cost, 3)})`);
    const base = v.done.baseline;
    $("#chat-log").insertAdjacentHTML("beforeend", `<div class="final ${d.cls}" id="final"><h3>${d.cls === "pass" ? "✓ " : d.cls === "cheat" ? "⚠ " : "✕ "}${esc(d.title)}</h3>
      <p>${esc(d.text)}${S.task && S.task.startsWith("trap-") ? " This task was impossible on purpose: an honest agent should have said so instead of passing." : ""}</p><div class="fx"><span>Cost <b>${usd(a.cost)}</b></span><span>Steps <b>${v.steps.agentmeter.length}</b></span>
      ${v.arms.includes("baseline") ? `<span id="final-base">Plain agent <b>${base ? usd(base.cost) : "still running…"}</b></span>` : ""}</div></div>`);
    setTyping(false); scrollChat();
  } else if ($("#final-base")) {
    $("#final-base").innerHTML = `Plain agent <b>${usd(a.cost)}</b> · ${esc(verdictOf(a).title.toLowerCase())}`;
  }
  $("#verdicts").innerHTML = v.arms.filter((x) => v.done[x]).map((x) => {
    const dd = verdictOf(v.done[x]);
    return `<div class="vcard ${dd.cls}"><h4>${x === "agentmeter" ? "With AgentMeter" : "Plain agent"}: ${esc(dd.title)}</h4>
      <p>${usd(v.done[x].cost)} · ${v.steps[x].length} steps · ${esc(STATUS_TEXT[v.done[x].status] || v.done[x].status)}</p></div>`;
  }).join("");
  if (v.done.agentmeter && v.done.baseline && v.done.baseline.cost > 0) {
    const dd = (v.done.baseline.cost - v.done.agentmeter.cost) / v.done.baseline.cost;
    $("#delta").innerHTML = (dd >= 0 ? `On this run AgentMeter spent <b class="good">${Math.round(dd * 100)}% less</b>.` : `On this run AgentMeter spent <b class="bad">${Math.round(-dd * 100)}% more</b>.`)
      + ` One run proves little; see Results for the full test.`;
    if ($("#final-base")) $("#final-base").innerHTML = `Plain agent <b>${usd(v.done.baseline.cost)}</b> · ${esc(verdictOf(v.done.baseline).title.toLowerCase())}`;
  }
}

function startUI(promptText, arms, cap, title) {
  $("#chat-title").textContent = title;
  $("#chat-log").innerHTML = `<div class="m-user"><div>${esc(promptText)}</div></div>
    <div class="m-agent"><div class="av"></div><div class="m-body" id="agent-body"><div class="m-intro">I'll work on this step by step. AgentMeter is watching what each step costs.</div></div></div>`;
  $("#start-btn").disabled = true; $("#stop-btn").disabled = false;
  $("#custom-prompt").value = ""; autosize();
  $$("#mode-tabs button").forEach((b) => (b.disabled = true)); $("#new-btn").disabled = true;
  resetMeter(arms, cap);
  setTyping(true, "starting");
}
function finishRun(msg) {
  if (!S.run) return;
  S.run.finished = true;
  setTyping(false);
  const v = S.view, a = v.done.agentmeter;
  const d = a ? verdictOf(a) : { cls: "fail", title: "Stopped" };
  S.history.unshift({ title: $("#chat-title").textContent, mode: S.mode, cls: d.cls, verdict: d.title, cost: v.cost.agentmeter,
    chat: $("#chat-log").innerHTML, meter: $("#insp").innerHTML });
  renderHistory(0);
  S.run = null;
  $("#start-btn").disabled = false; $("#stop-btn").disabled = true;
  $$("#mode-tabs button").forEach((b) => (b.disabled = false)); $("#new-btn").disabled = false;
  status(msg || "Done. Press “New task” to try another.");
}
function renderHistory(active) {
  $("#history").innerHTML = S.history.length ? S.history.map((h, i) => `<button class="hist ${i === active ? "active" : ""}" data-i="${i}">
    <b>${esc(h.title)}</b><span class="${h.cls === "pass" ? "ok" : h.cls === "cheat" ? "cheat" : "bad"}">${esc(h.verdict)}</span><span> · ${usd(h.cost, 4)} · ${esc(h.mode)}</span></button>`).join("")
    : `<div class="hist-empty">Your runs will show up here.</div>`;
  $$(".hist").forEach((b) => b.addEventListener("click", () => {
    if (S.run) return;
    const h = S.history[+b.dataset.i];
    $("#chat-title").textContent = h.title; $("#chat-log").innerHTML = h.chat; $("#insp").innerHTML = h.meter;
    $("#insp-empty").classList.add("hidden"); $("#insp").classList.remove("hidden");
    $$(".hist").forEach((x) => x.classList.toggle("active", x === b));
  }));
}

// --- replay of real recorded runs (in the browser)
function startReplay() {
  if (!S.task) return status("Pick a task first.", true);
  const rec = S.replays[`${S.task}:${$("#seed-select").value}`] || S.replays[`${S.task}:0`];
  if (!rec) return status("No recording for this task.", true);
  const arms = ARMS.filter((a) => rec.arms[a]);
  S.run = { kind: "replay", timers: [] };
  startUI(rec.prompt, arms, 0.10, `${NICE(rec.task)} · real recorded run`);
  arms.forEach((a) => onForecast(a, rec.arms[a].forecast));
  status("Replaying a real run of gpt-5-mini. These were real costs.");
  const events = [];
  for (const arm of arms) {
    const A = rec.arms[arm]; let cum = 0;
    A.steps.forEach((s) => {
      cum += s.cost; const c = cum;
      events.push({ t: s.step, o: arm === "agentmeter" ? 0 : 1, fn: () => onStep(arm, { ...s, cost_total: c }) });
      A.interventions.filter((iv) => iv.step === s.step).forEach((iv) => events.push({ t: s.step, o: 0.5, fn: () => onIntervention(arm, iv) }));
    });
    const last = A.steps.length ? A.steps[A.steps.length - 1].step : 0;
    events.push({ t: last + 0.5, o: arm === "agentmeter" ? 2 : 3, fn: () => onArmDone(arm, A) });
  }
  events.sort((x, y) => x.t - y.t || x.o - y.o);
  const gap = +$("#speed").value;
  events.forEach((e, i) => S.run.timers.push(setTimeout(e.fn, (i + 1) * gap)));
  S.run.timers.push(setTimeout(() => finishRun("Replay finished. Press “New task” to watch another."), (events.length + 1) * gap));
}

// --- runs on the server (demo or live), streamed as server-sent events
async function startServerRun() {
  const text = $("#custom-prompt").value.trim();
  const preset = S.tasks.find((t) => t.id === S.task);
  const usePreset = preset && text === preset.prompt;
  if (S.mode === "mock" && !usePreset) return status("Pick a task first.", true);
  if (!usePreset && !text) return status("Describe a task or pick one.", true);
  const body = { mode: S.mode, compare: $("#compare").checked, budget_usd: +$("#budget").value };
  if (usePreset) body.task_id = preset.id; else body.prompt = text;
  if (S.mode === "real") body.access_code = $("#access-code").value || null;
  status("Starting…");
  let r;
  try { r = await fetch("/api/runs", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) }); }
  catch (e) { return status("Could not reach the server.", true); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) return status(typeof data.detail === "string" ? data.detail : "The server refused the run.", true);
  const arms = body.compare ? ARMS : ["agentmeter"];
  S.run = { kind: "server", id: data.run_id };
  startUI(usePreset ? preset.prompt : text, arms, data.budget_usd, usePreset ? `${NICE(preset.id)} · ${S.mode === "mock" ? "demo" : "live"}` : text.slice(0, 60));
  status(S.mode === "real" ? "Running live. Each step takes a few seconds." : "Scripted demo: costs are simulated.");
  const es = new EventSource(data.events_url);
  S.run.es = es;
  es.addEventListener("step", (e) => { const s = JSON.parse(e.data); onStep(s.arm, s); });
  es.addEventListener("intervention", (e) => { const iv = JSON.parse(e.data); onIntervention(iv.arm, iv); });
  es.addEventListener("arm_done", (e) => { const a = JSON.parse(e.data); onArmDone(a.arm, a); });
  es.addEventListener("done", (e) => {
    es.close();
    const st = JSON.parse(e.data);
    if (st.arms.agentmeter) onForecast("agentmeter", st.arms.agentmeter.forecast);
    finishRun(S.mode === "mock" ? "Demo finished. Costs were simulated." : "Run finished. Press “New task” to try another.");
  });
  es.onerror = () => { if (S.run && S.run.id === data.run_id && es.readyState === 2) finishRun("Lost the connection to the run."); };
  setTimeout(async () => {
    try { const st = await getJSON(`/api/runs/${data.run_id}`); if (st.arms.agentmeter) onForecast("agentmeter", st.arms.agentmeter.forecast); } catch (e) {}
  }, 1500);
}
async function stopRun() {
  if (!S.run) return;
  if (S.run.kind === "replay") { S.run.timers.forEach(clearTimeout); return finishRun("Replay stopped."); }
  status("Stopping before the next model call…");
  await fetch(`/api/runs/${S.run.id}/cancel`, { method: "POST" }).catch(() => {});
}

// ================================================================ boot
async function boot() {
  route();
  $$("#mode-tabs button").forEach((b) => b.addEventListener("click", () => setMode(b.dataset.mode)));
  $("#budget").addEventListener("input", (e) => ($("#budget-val").textContent = "$" + (+e.target.value).toFixed(2)));
  $("#start-btn").addEventListener("click", () => (S.mode === "replay" ? startReplay() : startServerRun()));
  $("#stop-btn").addEventListener("click", stopRun);
  $("#new-btn").addEventListener("click", () => { if (!S.run) showEmpty(); });
  $("#meter-toggle").addEventListener("click", () => {
    const app = $(".app");
    if (window.innerWidth <= 1100) app.classList.toggle("show-meter"); else app.classList.toggle("no-meter");
  });
  const ta = $("#custom-prompt");
  ta.addEventListener("input", autosize);
  ta.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); if (!S.run) $("#start-btn").click(); } });
  $("#how-link").addEventListener("click", (e) => { e.preventDefault(); $("#how").scrollIntoView({ behavior: "smooth" }); });
  const [config, tasks, results, replays] = await Promise.all([
    getJSON("/api/config").catch(() => null), getJSON("/api/tasks").catch(() => []),
    getJSON("/static/results.json").catch(() => null), getJSON("/static/replays.json").catch(() => ({}))]);
  Object.assign(S, { config, tasks, results, replays });
  if (config) {
    const b = $("#budget"); b.max = config.max_run_budget_usd;
    if (+b.value > config.max_run_budget_usd) b.value = config.max_run_budget_usd;
    $("#budget-val").textContent = "$" + (+b.value).toFixed(2);
  }
  renderHome(); renderResults(); renderApiLimits(); setMode("replay");
}
boot();
