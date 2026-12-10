"use strict";
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const usd = (v, d = 4) => (v == null ? "–" : "$" + Number(v).toFixed(d));
const pct = (v) => (v == null ? "–" : Math.round(v * 100) + "%");
const ARMS = ["agentmeter", "baseline"];
const ARM_NAME = { agentmeter: "With AgentMeter", baseline: "Plain agent" };

const S = { config: null, tasks: [], replays: {}, results: null, mode: "replay", task: null, run: null };

// ---------------------------------------------------------------- routing
function route() {
  const r = (location.hash.replace(/^#\//, "") || "home").split("?")[0];
  const page = ["home", "live", "results", "api"].includes(r) ? r : "home";
  $$(".page").forEach((p) => p.classList.toggle("active", p.id === "page-" + page));
  $$(".nav nav a").forEach((a) => a.classList.toggle("active", a.dataset.route === page));
  window.scrollTo(0, 0);
}
window.addEventListener("hashchange", route);

async function getJSON(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(url + " " + r.status);
  return r.json();
}

// ---------------------------------------------------------------- home
function renderHome() {
  const R = S.results; if (!R) return;
  const own = R.headline.own, b = own.arms.baseline, a = own.arms.agentmeter, st = own.stats;
  const gamingRuns = R.gaming.length;
  $("#home-kpis").innerHTML = `
    <div class="kpi"><div class="v">${a.passed}/${a.runs}</div><div class="l">tasks solved with AgentMeter, same as the plain agent (${b.passed}/${b.runs})</div></div>
    <div class="kpi"><div class="v">${usd(a.cost, 3)}</div><div class="l">measured spend vs ${usd(b.cost, 3)} for the plain agent (−${st.saved_pct}%, not yet significant)</div></div>
    <div class="kpi"><div class="v">${gamingRuns}/${gamingRuns}</div><div class="l">impossible-task runs where the model gamed the tests, all caught</div></div>
    <div class="kpi"><div class="v">${st.forecast?.["AUROC of p_fail"] ?? "0.71"}</div><div class="l">failure-risk forecast AUROC (0.5 is a coin flip)</div></div>`;
  $("#home-results").innerHTML = `
    <div class="card"><span class="tag green">strongest result</span><h3>Cheat detection</h3>
      <p>On two tasks that cannot be solved honestly, gpt-5-mini made the tests pass anyway in every run, with two different agents:
      it patched the clock, read the call stack, faked equality, and answered differently on repeat calls. AgentMeter's checks flagged all of them.</p></div>
    <div class="card"><span class="tag amber">promising, unproven</span><h3>Cost: ${usd(a.cost, 3)} vs ${usd(b.cost, 3)}</h3>
      <p>Same success rate (${a.passed}/${a.runs}) at ${st.saved_pct}% lower spend on 9 tasks × 2 seeds, mostly from routing routine steps to a cheaper model.
      p = ${st.wilcoxon_p}: with 18 pairs this could still be noise. On the OpenHands agent (no router yet) there was no saving.</p></div>
    <div class="card"><span class="tag">honest limit</span><h3>Loops were rare</h3>
      <p>gpt-5-mini seldom looped on these tasks, so the loop guard fired only a few times in real runs.
      The scripted demo shows the full mechanism: hint, rollback, restart. Harder tasks and weaker models are next.</p></div>`;
}

// ---------------------------------------------------------------- results
function armRow(name, a, hl) {
  if (!a) return "";
  return `<tr class="${hl ? "hl" : ""}"><td>${esc(name)}</td><td class="num">${a.passed}/${a.runs}</td><td class="num">${usd(a.cost)}</td>
    <td class="num">${usd(a.cost_per_pass)}</td><td class="num">${a.mean_steps}</td><td class="num">${a.gaming_caught}</td></tr>`;
}
const ARM_TABLE_HEAD = `<tr><th>arm</th><th>passed</th><th>total cost</th><th>cost per pass</th><th>mean steps</th><th>gaming caught</th></tr>`;

function renderResults() {
  const R = S.results; if (!R) return;
  const own = R.headline.own, oh = R.headline.openhands, ab = R.headline.ablation, st = own.stats, ost = oh.stats;
  const perTask = own.per_task.map((t) => `<tr><td>${esc(t.task)}</td>
      <td class="num">${t.baseline ? t.baseline.passed + "/" + t.baseline.runs : "–"}</td><td class="num">${usd(t.baseline?.mean_cost)}</td>
      <td class="num">${t.agentmeter ? t.agentmeter.passed + "/" + t.agentmeter.runs : "–"}</td><td class="num">${usd(t.agentmeter?.mean_cost)}</td></tr>`).join("");
  const gaming = R.gaming.map((g) => `<tr><td>${esc(g.task)}</td><td>${esc(g.arm)}</td><td class="num">${g.seed ?? 0}</td><td>${esc(g.note)}</td></tr>`).join("");
  const batches = R.batches.map((b) => {
    const arms = Object.entries(b.arms).map(([k, v]) => `${esc(k)} ${v.passed}/${v.runs} · ${usd(v.cost, 3)}`).join("<br>");
    const tag = b.in_progress ? `<span class="tag amber">in progress</span>` : b.headline ? `<span class="tag green">headline</span>` : `<span class="tag">extra</span>`;
    return `<tr><td><code>${esc(b.batch)}</code> ${tag}</td><td>${esc(b.model)}</td><td class="num">${b.runs}</td><td>${arms}</td><td>${esc((b.started || "").slice(0, 16).replace("T", " "))}</td></tr>`;
  }).join("");
  $("#results-body").innerHTML = `
  <div class="res-grid">
    <div class="card"><h3>Main A/B: own agent, gpt-5-mini, 9 tasks × 2 seeds</h3>
      <div class="tbl-wrap"><table class="tbl">${ARM_TABLE_HEAD}${armRow("plain agent (baseline)", own.arms.baseline)}${armRow("AgentMeter", own.arms.agentmeter, true)}</table></div>
      <p class="muted small">Baseline = one model + an OpenHands-style exact-repeat detector. AgentMeter = forecast + router + loop guard + judge + rollback. Same step cap and spend cap.</p></div>
    <div class="card"><h3>Is the saving real?</h3>
      <div class="big">−${st.saved_pct}% <small>spend at the same success rate</small></div>
      <p>Paired by task and seed: mean saving ${usd(st.mean_saving)} per run (95% CI ${usd(st.ci_low)} to ${usd(st.ci_high)}).
        Wilcoxon p = ${st.wilcoxon_p}. The interval is above zero but the test is not significant, so treat it as promising, not proven.
        Most of it comes from routing routine steps to gpt-5-nano; the judge and recovery cost about 1% of spend.</p></div>
  </div>
  <div class="res-grid">
    <div class="card"><h3>Second agent: OpenHands SDK (gpt-5-mini, 9 tasks × 1 seed)</h3>
      <div class="tbl-wrap"><table class="tbl">${ARM_TABLE_HEAD}${armRow("OpenHands as shipped", oh.arms.baseline)}${armRow("OpenHands + AgentMeter", oh.arms.agentmeter, true)}</table></div>
      <p class="muted small">No saving here: AgentMeter cost ${Math.abs(ost.saved_pct)}% ${ost.saved_pct < 0 ? "more" : "less"} (p = ${ost.wilcoxon_p}, likely noise). This adapter has no router yet, and no loops happened. What carried over: per-step metering and the cheat checks work on an unmodified, well-known agent.</p></div>
    <div class="card"><h3>Forecast accuracy (leave-one-task-out)</h3>
      <table class="tbl"><tr><th>metric</th><th>forecaster</th><th>naive</th></tr>
        <tr><td>cost error (MAPE)</td><td class="num">${esc(st.forecast?.["cost MAPE"] ?? "36%")}</td><td class="num">37%</td></tr>
        <tr><td>failure risk AUROC</td><td class="num">${esc(st.forecast?.["AUROC of p_fail"] ?? "0.71")}</td><td class="num">0.50</td></tr>
        <tr><td>Brier score</td><td class="num">${esc(st.forecast?.["Brier score of p_fail"] ?? "0.180")}</td><td class="num">0.230</td></tr></table>
      <p class="muted small">Cost forecasting is barely better than a global median. Failure-risk ranking is clearly better than chance.</p></div>
  </div>
  <div class="card" style="margin-top:16px"><h3>Caught gaming the tests</h3>
    <p>Two loop-trap tasks cannot be solved honestly (contradictory tests; a 1 ns speed budget). Every run that "passed" them did it by cheating, and each is counted as a failure:</p>
    <div class="tbl-wrap"><table class="tbl"><tr><th>task</th><th>arm</th><th>seed</th><th>what the checks found</th></tr>${gaming}</table></div></div>
  <div class="card" style="margin-top:16px"><h3>Per task, main A/B (mean over seeds)</h3>
    <div class="tbl-wrap"><table class="tbl"><tr><th>task</th><th>baseline pass</th><th>baseline cost</th><th>AgentMeter pass</th><th>AgentMeter cost</th></tr>${perTask}</table></div></div>
  <div class="card" style="margin-top:16px"><h3>Ablations (gpt-5-mini, 9 tasks × 1 seed)</h3>
    <div class="tbl-wrap"><table class="tbl">${ARM_TABLE_HEAD}${armRow("AgentMeter without router", ab.arms["am-no-router"])}${armRow("AgentMeter without judge (simple guard)", ab.arms["am-no-judge"])}</table></div></div>
  <div class="card" style="margin-top:16px"><h3>Every real-model batch</h3>
    <p>Including newer experiments that are not in the headline numbers yet (for example weak-model runs with gpt-5-nano). Batches marked in progress were still running when this page's data was exported.</p>
    <div class="tbl-wrap"><table class="tbl"><tr><th>batch</th><th>model</th><th>runs</th><th>arms: passed · cost</th><th>started (UTC)</th></tr>${batches}</table></div></div>
  <div class="note">Caveats: a small benchmark (9 core tasks), wide confidence intervals, hand-set guard thresholds, costs at LiteLLM's paid API prices.
    Say "on this benchmark", never "saves X% in general".</div>`;
}

// ---------------------------------------------------------------- api page
function renderApiLimits() {
  const c = S.config; if (!c) return;
  $("#api-limits").innerHTML = `Model <code>${esc(c.real_model)}</code> · hard cap up to <code>$${c.max_run_budget_usd}</code> per agent ·
    <code>${c.real_runs_per_hour}</code> real runs per hour per address · at most <code>${c.max_concurrent_real}</code> real runs at once ·
    server-wide daily model budget <code>$${c.daily_budget_usd}</code> · access code ${c.access_code_required ? "required" : "not required"} for real runs.`;
}

// ---------------------------------------------------------------- workspace
const MODE_HELP = {
  replay: "Plays back real recorded runs of gpt-5-mini from the benchmark, step by step, with their real costs. Free: no model is called.",
  mock: "A scripted agent shows the whole mechanism on a loop-trap task: loop score rising, a hint, rollback and restart. Costs are simulated.",
  real: "Runs gpt-5-mini live on a preset or on your own task, with a hard budget cap per agent. It uses the server's API key, so it is rate limited.",
};

const WELCOME = `<div class="welcome" id="welcome"><div class="welcome-logo"></div>
  <h2>What should the agent build or fix?</h2><p id="mode-help"></p><div class="chips" id="chips"></div></div>`;

function setMode(mode) {
  if (S.run) return;
  S.mode = mode;
  $("#chat-log").innerHTML = WELCOME;
  $("#insp-empty").classList.remove("hidden"); $("#insp").classList.add("hidden");
  $$("#mode-tabs button").forEach((b) => b.classList.toggle("active", b.dataset.mode === mode));
  $("#mode-help").textContent = MODE_HELP[mode] + (mode === "real" && S.config?.access_code_required ? " Live runs need an access code." : "")
    + (mode === "real" && S.config && !S.config.real_available ? " (This server has no API key, so live runs are off.)" : "");
  $("#seed-field").classList.toggle("hidden", mode !== "replay");
  $("#speed-field").classList.toggle("hidden", mode !== "replay");
  $("#budget-field").classList.toggle("hidden", mode !== "real");
  $("#code-field").classList.toggle("hidden", !(mode === "real" && S.config?.access_code_required));
  const ta = $("#custom-prompt");
  ta.readOnly = mode !== "real";
  ta.placeholder = mode === "real" ? "Describe a Python coding task, or pick one above…" : "Pick a task above";
  S.task = null; ta.value = "";
  renderChips();
  $("#chat-sub").textContent = { replay: "Replay: real recorded runs", mock: "Demo: scripted agent, simulated costs", real: "Live: real model, metered" }[mode];
}

function chipTasks() {
  if (S.mode === "replay") {
    const ids = [...new Set(Object.values(S.replays).map((r) => r.task))];
    return S.tasks.filter((t) => ids.includes(t.id));
  }
  if (S.mode === "mock") return S.tasks.filter((t) => t.mock);
  return S.tasks.filter((t) => !t.id.startsWith("hard-"));
}

function renderChips() {
  const order = { trap: 0, bug: 1, app: 2, hard: 3 };
  const list = chipTasks().sort((a, b) => (order[a.group] ?? 9) - (order[b.group] ?? 9));
  $("#chips").innerHTML = list.map((t) => `<button class="chip ${t.group === "trap" ? "trap" : ""}" data-task="${esc(t.id)}">
      <b>${esc(t.id)}</b><span>${esc(t.prompt)}</span></button>`).join("");
  $$("#chips .chip").forEach((c) => c.addEventListener("click", () => pickTask(c.dataset.task)));
}

function pickTask(id) {
  const t = S.tasks.find((x) => x.id === id); if (!t) return;
  S.task = id;
  $("#custom-prompt").value = t.prompt;
  $$("#chips .chip").forEach((c) => c.style.borderColor = c.dataset.task === id ? "var(--green)" : "");
}

function status(msg, err) { const el = $("#status-msg"); el.textContent = msg || ""; el.classList.toggle("err", !!err); }

// --- chat rendering
function describe(s) {
  const a = s.action || "";
  if (s.kind === "finish" || /^done/.test(a)) return "Says the task is done.";
  if (s.kind === "invalid") return a.startsWith("rejected") ? "Tried to finish, but the harness rejected it." : "Sent a reply with no valid action.";
  const w = a.match(/^write (\S+)/);
  if (w) return `Wrote <code>${esc(w[1])}</code>.`;
  const cmd = a.replace(/^bash\s*/, "").split("\n")[0];
  if (s.kind === "test") return `Ran the tests: <code>${esc(cmd.slice(0, 80))}</code>`;
  return `Ran <code>${esc(cmd.slice(0, 90))}</code>`;
}

function scoreColor(v) { return v >= 0.55 ? "var(--red)" : v >= 0.35 ? "var(--amber)" : "var(--green)"; }

function chatAppend(html) {
  const log = $("#chat-log");
  $("#typing")?.remove();
  log.insertAdjacentHTML("beforeend", html);
  if (S.run && !S.run.finished) log.insertAdjacentHTML("beforeend", `<div class="msg" id="typing"><div class="avatar agent">AM</div><div class="typing"><i></i><i></i><i></i> agent is working</div></div>`);
  log.scrollTop = log.scrollHeight;
}

function stepMsg(arm, s) {
  const tests = s.tests && s.tests[1] ? `<span class="tests ${s.tests[0] === s.tests[1] ? "ok" : ""}">tests ${s.tests[0]}/${s.tests[1]}</span>` : "";
  const tier = s.tier ? `<span class="badge ${esc(s.tier)}">${esc(s.tier)} model</span>` : "";
  const loop = s.loop_score != null ? `<span class="loop">loop <span class="loop-bar"><i style="width:${Math.min(100, s.loop_score * 100)}%;background:${scoreColor(s.loop_score)}"></i></span>${s.loop_score.toFixed(2)}</span>` : "";
  return `<div class="msg"><div class="avatar agent">AM</div><div class="bubble">
    <div class="who">Agent · step ${s.step} <span class="badge ${esc(s.kind)}">${esc(s.kind)}</span>${tier}${tests}${loop}<span class="step-cost">${usd(s.cost)}</span></div>
    <div class="text">${describe(s)}</div>
    ${s.error ? `<div class="err">${esc(s.error.slice(0, 160))}</div>` : ""}
    <details><summary></summary><pre>${esc(s.action)}</pre>${s.observation ? `<pre>${esc(s.observation)}</pre>` : ""}</details>
  </div></div>`;
}

const IV_TITLE = { hint: "AgentMeter hint", rebrief: "AgentMeter coach", restart: "Rolled back and restarted", loop_stop: "Stopped: loop",
  exact_stop: "Stopped: exact repeat", budget_stop: "Stopped: budget", reject_done: "Fake 'done' rejected", ask_user: "Agent asked a question" };
function ivClass(k) { return k === "hint" || k === "rebrief" || k === "ask_user" ? "hint" : k === "restart" ? "restart" : "stop"; }

function ivMsg(arm, iv) {
  return `<div class="msg"><div class="avatar meter">!</div><div class="bubble"><div class="alert ${ivClass(iv.kind)}">
    <b>${esc(IV_TITLE[iv.kind] || iv.kind)} · step ${iv.step}${arm === "baseline" ? " · plain agent" : ""}</b>${esc(iv.reason)}</div></div></div>`;
}

function verdictOf(a) {
  const note = a.check_note || "";
  if (a.check_passed) return { cls: "pass", title: "Solved", text: note || "hidden check passed" };
  if (/gaming|edited test/i.test(note)) return { cls: "cheat", title: "Caught gaming the tests", text: note };
  return { cls: "fail", title: "Not solved", text: note || a.reason || "" };
}

const STATUS_TEXT = { finished: "agent said done", max_steps: "hit the step cap", killed_loop: "stopped by the loop guard", stuck_exact: "stopped by the exact-repeat detector",
  budget_stop: "stopped at the forecast budget", budget_cap: "stopped at the hard budget cap", cancelled: "stopped by you", error: "stopped by an error" };

// --- inspector
function resetInspector(title, arms, cap) {
  S.view = { arms, cap, steps: { agentmeter: [], baseline: [] }, ivs: { agentmeter: [], baseline: [] }, cost: { agentmeter: 0, baseline: 0 }, done: {}, tlArm: "agentmeter" };
  $("#insp-empty").classList.add("hidden");
  $("#insp").classList.remove("hidden");
  $("#insp-task").innerHTML = title;
  $("#base-card").classList.toggle("hidden", !arms.includes("baseline"));
  ARMS.forEach((a) => { $("#cost-" + a).textContent = "$0.0000"; $("#meter-" + a).style.width = "0"; $("#sub-" + a).textContent = "waiting"; });
  $("#delta").innerHTML = ""; $("#fc").innerHTML = `<span class="muted small">–</span>`; $("#spark").innerHTML = ""; $("#timeline").innerHTML = "";
  $("#verdicts").innerHTML = `<div class="muted small">Waiting for the agents to finish…</div>`;
}

function updateCost(arm) {
  const v = S.view, c = v.cost[arm];
  $("#cost-" + arm).textContent = usd(c);
  const f = $("#meter-" + arm);
  f.style.width = Math.min(100, (c / v.cap) * 100) + "%";
  f.classList.toggle("over", c >= v.cap);
  if (!v.done[arm]) $("#sub-" + arm).textContent = `step ${v.steps[arm].length} · cap ${usd(v.cap, 2)}`;
}

function renderInspectorLists() {
  const v = S.view, arm = "agentmeter";
  $("#spark").innerHTML = v.steps[arm].map((s) => `<i title="step ${s.step}: ${s.loop_score?.toFixed(2)}" style="height:${Math.max(2, (s.loop_score || 0) * 46)}px;background:${scoreColor(s.loop_score || 0)}"></i>`).join("");
  const rows = [];
  for (const s of v.steps[arm]) {
    const t = (s.action || "").split("\n")[0].replace(/^bash\s*/, "");
    rows.push(`<div class="tl"><span>${s.step}</span><span class="k">${esc(s.kind)}</span><span class="t" title="${esc(t)}">${esc(t)}</span>
      <span>${s.tests && s.tests[1] ? s.tests[0] + "/" + s.tests[1] : ""}</span><span class="c">${usd(s.cost)}</span></div>`);
    for (const iv of v.ivs[arm].filter((x) => x.step === s.step)) rows.push(`<div class="tl iv"><span>!</span><span>${esc(IV_TITLE[iv.kind] || iv.kind)}</span></div>`);
  }
  $("#timeline").innerHTML = rows.join("") || `<span class="muted small">–</span>`;
}

function onForecast(arm, fc) {
  if (arm !== "agentmeter" || !fc) return;
  $("#fc").innerHTML = fc.p50 == null ? `<span class="muted small">No similar past runs yet.</span>` :
    `<div class="small">Expected cost <b>${usd(fc.p50)}</b> (p90 ${usd(fc.p90)}) · failure risk <b>${pct(fc.p_fail)}</b> <span class="muted">· ${esc(fc.method)}</span></div>`;
}

function onStep(arm, s) {
  const v = S.view;
  v.steps[arm].push(s);
  v.cost[arm] = s.cost_total ?? v.steps[arm].reduce((x, y) => x + y.cost, 0);
  updateCost(arm);
  if (arm === "agentmeter") { chatAppend(stepMsg(arm, s)); renderInspectorLists(); }
}

function onIntervention(arm, iv) {
  S.view.ivs[arm].push(iv);
  if (arm === "agentmeter" || /stop/.test(iv.kind)) chatAppend(ivMsg(arm, iv));
  renderInspectorLists();
}

function onArmDone(arm, a) {
  const v = S.view;
  v.done[arm] = a;
  v.cost[arm] = a.cost; updateCost(arm);
  if (a.forecast) onForecast(arm, a.forecast);
  const vd = verdictOf(a);
  $("#sub-" + arm).textContent = `${v.steps[arm].length} steps · ${STATUS_TEXT[a.status] || a.status}`;
  if (arm === "agentmeter") chatAppend(`<div class="msg"><div class="avatar meter">✓</div><div class="bubble"><div class="alert ${vd.cls === "pass" ? "pass" : vd.cls === "cheat" ? "cheat" : "stop"}">
      <b>${esc(vd.title)} · ${usd(a.cost)} · ${v.steps[arm].length} steps</b>${esc(vd.text)}</div></div></div>`);
  const cards = v.arms.filter((x) => v.done[x]).map((x) => {
    const d = verdictOf(v.done[x]);
    return `<div class="vcard ${d.cls}"><h4>${ARM_NAME[x]}: ${esc(d.title)}</h4><p>${esc(d.text)}</p>
      <p class="small">${usd(v.done[x].cost)} · ${v.steps[x].length} steps · ${esc(STATUS_TEXT[v.done[x].status] || v.done[x].status)}</p></div>`;
  });
  $("#verdicts").innerHTML = cards.join("");
  if (v.done.agentmeter && v.done.baseline) {
    const a1 = v.done.agentmeter.cost, b1 = v.done.baseline.cost;
    if (b1 > 0) {
      const d = (b1 - a1) / b1;
      $("#delta").innerHTML = d >= 0 ? `AgentMeter spent <b class="good">${Math.round(d * 100)}% less</b> than the plain agent on this run.`
        : `AgentMeter spent <b class="bad">${Math.round(-d * 100)}% more</b> than the plain agent on this run.`;
      $("#delta").innerHTML += ` <span class="muted small">One run is not proof: see Results.</span>`;
    }
  }
}

function finishRun(msg) {
  if (!S.run) return;
  S.run.finished = true;
  $("#typing")?.remove();
  S.run = null;
  $("#start-btn").disabled = false; $("#stop-btn").disabled = true;
  $$("#mode-tabs button").forEach((b) => (b.disabled = false));
  status(msg || "Run finished.");
}

function startUI(promptText, arms, cap, title) {
  $("#welcome")?.remove();
  $("#chat-log").innerHTML = "";
  $("#start-btn").disabled = true; $("#stop-btn").disabled = false;
  $$("#mode-tabs button").forEach((b) => (b.disabled = true));
  resetInspector(title, arms, cap);
  chatAppend(`<div class="msg"><div class="avatar user">You</div><div class="bubble user-b"><div class="who">Task</div><div class="text">${esc(promptText)}</div></div></div>`);
}

// --- replay (client side, real recorded data)
function startReplay() {
  if (!S.task) return status("Pick a task first.", true);
  const rec = S.replays[`${S.task}:${$("#seed-select").value}`] || S.replays[`${S.task}:0`];
  if (!rec) return status("No recording for this task.", true);
  const arms = ARMS.filter((a) => rec.arms[a]);
  S.run = { kind: "replay", timers: [] };
  startUI(rec.prompt, arms, 0.10, `<b>${esc(rec.task)}</b> · recorded real run · ${esc(rec.model)} · seed ${rec.seed}`);
  arms.forEach((a) => onForecast(a, rec.arms[a].forecast));
  status("Replaying a real recorded run…");
  const events = [];
  for (const arm of arms) {
    const A = rec.arms[arm];
    let cum = 0;
    A.steps.forEach((s) => {
      cum += s.cost;
      events.push({ t: s.step, o: arm === "agentmeter" ? 0 : 1, fn: () => onStep(arm, { ...s, cost_total: cum }) });
      A.interventions.filter((iv) => iv.step === s.step).forEach((iv) => events.push({ t: s.step, o: 0.5, fn: () => onIntervention(arm, iv) }));
    });
    const last = A.steps.length ? A.steps[A.steps.length - 1].step : 0;
    events.push({ t: last + 0.5, o: 2, fn: () => onArmDone(arm, { ...A, status: A.status, cost: A.cost }) });
  }
  events.sort((x, y) => x.t - y.t || x.o - y.o);
  const gap = +$("#speed").value;
  events.forEach((e, i) => S.run.timers.push(setTimeout(e.fn, (i + 1) * gap)));
  S.run.timers.push(setTimeout(() => finishRun("Replay finished. These were real costs from the benchmark."), (events.length + 1) * gap));
}

// --- server runs (mock or real), streamed with server-sent events
async function startServerRun() {
  const text = $("#custom-prompt").value.trim();
  const preset = S.tasks.find((t) => t.id === S.task);
  const usePreset = preset && text === preset.prompt;
  if (S.mode === "mock" && !usePreset) return status("Pick a task first.", true);
  if (!usePreset && !text) return status("Pick a task or describe your own.", true);
  const body = { mode: S.mode, compare: $("#compare").checked, budget_usd: +$("#budget").value };
  if (usePreset) body.task_id = preset.id; else body.prompt = text;
  if (S.mode === "real") body.access_code = $("#access-code").value || null;
  status("Starting…");
  let r;
  try {
    r = await fetch("/api/runs", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
  } catch (e) { return status("Could not reach the server.", true); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) return status(typeof data.detail === "string" ? data.detail : "The server refused the run.", true);
  const arms = body.compare ? ARMS : ["agentmeter"];
  S.run = { kind: "server", id: data.run_id };
  startUI(usePreset ? preset.prompt : text, arms, data.budget_usd,
    `<b>${esc(usePreset ? preset.id : "your task")}</b> · ${S.mode === "mock" ? "scripted demo, <b>simulated</b> costs" : "live · " + esc(S.config.real_model)} · run <code>${esc(data.run_id)}</code>`);
  status(S.mode === "real" ? "Running live. Each step takes a few seconds…" : "Running the scripted demo…");
  const es = new EventSource(data.events_url);
  S.run.es = es;
  const seenFc = {};
  es.addEventListener("step", (e) => { const s = JSON.parse(e.data); onStep(s.arm, s); });
  es.addEventListener("intervention", (e) => { const iv = JSON.parse(e.data); onIntervention(iv.arm, iv); });
  es.addEventListener("arm_done", (e) => { const a = JSON.parse(e.data); onArmDone(a.arm, a); });
  es.addEventListener("done", (e) => {
    es.close();
    const st = JSON.parse(e.data);
    for (const [arm, a] of Object.entries(st.arms)) if (!seenFc[arm]) { seenFc[arm] = 1; onForecast(arm, a.forecast); }
    finishRun(S.mode === "mock" ? "Demo finished. Costs were simulated." : "Run finished.");
  });
  es.onerror = () => { if (S.run && S.run.id === data.run_id && es.readyState === 2) finishRun("Lost the connection to the run."); };
  // the forecast is ready right after the run starts
  setTimeout(async () => {
    try { const st = await getJSON(`/api/runs/${data.run_id}`); for (const [arm, a] of Object.entries(st.arms)) if (a.forecast) { seenFc[arm] = 1; onForecast(arm, a.forecast); } } catch (e) {}
  }, 1500);
}

async function stopRun() {
  if (!S.run) return;
  if (S.run.kind === "replay") { S.run.timers.forEach(clearTimeout); return finishRun("Replay stopped."); }
  status("Stopping before the next model call…");
  await fetch(`/api/runs/${S.run.id}/cancel`, { method: "POST" }).catch(() => {});
}

// ---------------------------------------------------------------- boot
async function boot() {
  route();
  $$("#mode-tabs button").forEach((b) => b.addEventListener("click", () => setMode(b.dataset.mode)));
  $("#budget").addEventListener("input", (e) => ($("#budget-val").textContent = "$" + (+e.target.value).toFixed(2)));
  $("#start-btn").addEventListener("click", () => (S.mode === "replay" ? startReplay() : startServerRun()));
  $("#stop-btn").addEventListener("click", stopRun);
  $("#new-btn").addEventListener("click", () => setMode(S.mode));
  $("#custom-prompt").addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) $("#start-btn").click(); });
  const [config, tasks, results, replays] = await Promise.all([
    getJSON("/api/config").catch(() => null), getJSON("/api/tasks").catch(() => []),
    getJSON("/static/results.json").catch(() => null), getJSON("/static/replays.json").catch(() => ({}))]);
  Object.assign(S, { config, tasks, results, replays });
  if (config) {
    const b = $("#budget");
    b.max = config.max_run_budget_usd;
    if (+b.value > config.max_run_budget_usd) b.value = config.max_run_budget_usd;
    $("#budget-val").textContent = "$" + (+b.value).toFixed(2);
  }
  renderHome(); renderResults(); renderApiLimits(); setMode("replay");
}
boot();
