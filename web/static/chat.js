"use strict";
// Chat: one question, two real answers (with AgentMeter and without). Uses the helpers in app.js.
// Conversations live in this tab only (sessionStorage). The OpenAI key is never put there.

const SIDES = ["agentmeter", "baseline"];
const SIDE_NAME = { agentmeter: "With AgentMeter", baseline: "Normal" };
const C = { list: [], cur: null, compare: true, model: "same", busy: null, pay: null };
const STARTERS = [
  ["Explain something", "Why is the sky blue but sunsets are red?"],
  ["Write something", "Write a short, polite email asking my professor for a two-day extension."],
  ["Work something out", "I save 200 a month at 6% yearly interest. How many months until I have 10,000? Show the steps."],
  ["Help with code", "Write a Python function that returns the n most common words in a text, ignoring case and punctuation."],
];
const secs = (ms) => (ms == null ? "–" : (ms / 1000).toFixed(1) + " s");
const money = (v) => usd(v, v && v < 0.001 ? 5 : 4);

function chatSave() { try { sessionStorage.setItem("am-chats", JSON.stringify(C.list.slice(0, 20))); } catch (e) {} }
function chatLoad() {
  try { C.list = JSON.parse(sessionStorage.getItem("am-chats")) || []; } catch (e) { C.list = []; }
}

// ---- Markdown, escaped first so an answer can never inject markup
function mdInline(s) {
  const codes = [];
  s = s.replace(/`([^`\n]+)`/g, (_, c) => `\u0000${codes.push(c) - 1}\u0000`);
  s = s.replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>')
    .replace(/\*\*([^*\n]+)\*\*/g, "<b>$1</b>").replace(/(^|[\s(])\*([^*\s][^*\n]*)\*/g, "$1<em>$2</em>");
  return s.replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${codes[i]}</code>`);
}
function md(src) {
  const lines = esc(src).split("\n"), out = [];
  const isRow = (l) => /^\s*\|.*\|\s*$/.test(l || ""), cells = (l) => l.trim().slice(1, -1).split("|").map((x) => mdInline(x.trim()));
  const item = /^(\s*)([-*•]|\d+[.)])\s+(.*)$/;
  for (let i = 0; i < lines.length; i++) {
    const l = lines[i]; let m;
    if ((m = l.match(/^\s*```\s*([\w+#.-]*)/))) {
      const buf = [];
      while (++i < lines.length && !/^\s*```\s*$/.test(lines[i])) buf.push(lines[i]);
      out.push(`<div class="codebox"><div><span>${m[1] || "text"}</span><button type="button" data-copycode>${ic("copy", "width:13px;height:13px")} Copy</button></div><pre><code>${buf.join("\n")}</code></pre></div>`);
    } else if ((m = l.match(/^(#{1,6})\s+(.*)$/))) out.push(`<h4>${mdInline(m[2])}</h4>`);
    else if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(l)) out.push("<hr>");
    else if (isRow(l) && /^[\s|:-]+$/.test(lines[i + 1] || "") && /-/.test(lines[i + 1])) {
      const head = cells(l), rows = []; i++;
      while (isRow(lines[i + 1])) rows.push(cells(lines[++i]));
      out.push(`<div class="tscroll"><table class="t"><tr>${head.map((c) => `<th>${c}</th>`).join("")}</tr>${rows.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")}</table></div>`);
    } else if (item.test(l)) {
      const items = []; i--;
      while (i + 1 < lines.length) {
        const n = lines[i + 1], k = n.match(item);
        if (k) { items.push({ d: Math.min(3, Math.floor(k[1].length / 2)), b: /\d/.test(k[2]) ? k[2] : "•", t: k[3] }); i++; }
        else if (/^\s{2,}\S/.test(n) && !/^\s*```/.test(n)) { items[items.length - 1].t += " " + n.trim(); i++; }
        else if (!n.trim() && item.test(lines[i + 2] || "")) i++;
        else break;
      }
      out.push(`<div class="mdlist">${items.map((x) => `<div style="margin-left:${x.d * 18}px"><i>${x.b}</i><span>${mdInline(x.t)}</span></div>`).join("")}</div>`);
    } else if (/^&gt;\s?/.test(l)) out.push(`<blockquote>${mdInline(l.replace(/^&gt;\s?/, ""))}</blockquote>`);
    else if (l.trim()) {
      const buf = [l];
      while (i + 1 < lines.length && lines[i + 1].trim() && !/^\s*```|^#{1,6}\s|^&gt;|^\s*\|/.test(lines[i + 1]) && !item.test(lines[i + 1])) buf.push(lines[++i]);
      out.push(`<p>${buf.map(mdInline).join("<br>")}</p>`);
    }
  }
  return out.join("");
}

// ---- who pays
function chatFreeOpen() { const c = S.config; return !!(c.free_live && c.chat_free_left > 0 && c.free_left_usd >= c.chat_worst_usd); }
function chatPays() {
  const o = [];
  if (chatFreeOpen()) o.push("free");
  o.push("own");
  if (S.config.access_code_enabled) o.push("code");
  return o;
}
function chatPay() { const p = chatPays(); return p.includes(C.pay) ? C.pay : p[0]; }
function payLine() {
  const p = chatPay(), n = S.config.chat_free_left;
  if (p === "free") return `<b>${n} free question${n === 1 ? "" : "s"}</b> left today. <button type="button" data-chatpay>Use my own key</button>`;
  if (p === "own") return keyLooksOk() ? `Paid with <b>your OpenAI key</b>. <button type="button" data-chatpay>Change</button>` : `${S.config.free_live ? "Free questions are used up for today. " : ""}<button type="button" data-chatpay>Add your OpenAI key</button> to ask.`;
  return S.access.trim() ? `Paid with the <b>access code</b>. <button type="button" data-chatpay>Change</button>` : `<button type="button" data-chatpay>Enter the access code</button> to ask.`;
}
function chatPayModal() {
  const names = { free: "Free questions", own: "My OpenAI key", code: "Access code" }, p = chatPay();
  modal(`<h2>Who pays for your questions?</h2>
    ${chatPays().length > 1 ? `<div class="paytabs" role="radiogroup" aria-label="Who pays">${chatPays().map((x) => `<button type="button" role="radio" aria-checked="${x === p}" class="${x === p ? "on" : ""}" data-cpay="${x}">${names[x]}</button>`).join("")}</div>` : ""}
    ${p === "free" ? `<p>The owner pays, up to ${S.config.chat_free_per_day} questions a day for each visitor, from a small daily budget shared by everyone.</p>`
    : p === "own" ? `<div class="keyrow"><label for="c-key" class="sr">Your OpenAI API key</label><input id="c-key" type="password" value="${esc(S.apiKey)}" placeholder="sk-…" autocomplete="off" spellcheck="false" data-lpignore="true"></div>
      <p>Each question calls OpenAI’s real models and costs a little money, usually well under one cent for both answers. Your key is sent with each question, used for it, and not saved by this site or this browser. Closing the tab clears it. <a href="https://platform.openai.com/api-keys" target="_blank" rel="noopener noreferrer">Make a key</a></p>`
    : `<div class="keyrow"><label for="c-code" class="sr">Access code</label><input id="c-code" type="password" value="${esc(S.access)}" placeholder="Access code" autocomplete="off" spellcheck="false"></div><p>The owner gives this code to people they invite.</p>`}
    <div class="acts"><button class="btn" data-close>Cancel</button><button class="btn primary" id="c-paysave">Done</button></div>`);
  $$("[data-cpay]").forEach((b) => b.addEventListener("click", () => { C.pay = b.dataset.cpay; closeModal(); chatFoot(); chatPayModal(); }));
  const save = () => {
    if ($("#c-key")) { S.apiKey = $("#c-key").value.trim(); if (!keyLooksOk()) return toast("That does not look like an OpenAI key. It starts with sk-.", true); }
    if ($("#c-code")) S.access = $("#c-code").value.trim();
    closeModal(); chatFoot(); $("#c-in")?.focus();
  };
  $("#c-paysave").addEventListener("click", save);
  $(".modal input")?.addEventListener("keydown", (e) => { if (e.key === "Enter") save(); });
  setTimeout(() => $(".modal input")?.focus(), 60);
}

// ---- drawing
const chatCur = () => C.list.find((c) => c.id === C.cur);
function sideHTML(side, a) {
  const body = a.state === "error" ? `<div class="c-err">${esc(a.error)}</div>`
    : a.text ? `<div class="md">${md(a.text)}</div>` : `<div class="c-wait"><i></i><i></i><i></i></div>`;
  const done = a.state === "done";
  return `<div class="c-top"><b>${SIDE_NAME[side]}</b>${a.model ? chip(a.model, "gray") : ""}<span class="sp"></span>${done ? `<button type="button" class="c-copy" data-copyans="${side}" title="Copy answer" aria-label="Copy answer">${ic("copy", "width:15px;height:15px")}</button>` : `<span class="c-state">${a.state === "error" ? "Failed" : a.checking ? "Checking the answer" : a.text ? "Writing" : "Thinking"}</span>`}</div>
    ${body}
    <div class="c-bot">${a.notes.length ? `<ul class="c-notes">${a.notes.map((n) => `<li class="${n.tone}">${esc(n.text)}</li>`).join("")}</ul>` : ""}
      <div class="c-nums"><span><small>Cost</small><b>${a.cost == null ? "–" : money(a.cost)}</b></span><span><small>Time</small><b>${done ? secs(a.ms) : "–"}</b></span><span><small>First words</small><b>${done ? secs(a.first_ms) : "–"}</b></span><span><small>Tokens</small><b>${done ? (a.tin + a.tout).toLocaleString("en-US") : "–"}</b></span></div></div>`;
}
function compareLine(t) {
  const a = t.a.agentmeter, b = t.a.baseline;
  if (!a || !b || a.state !== "done" || b.state !== "done") return "";
  const d = b.cost ? (b.cost - a.cost) / b.cost : 0, s = (a.ms - b.ms) / 1000;
  const cost = Math.abs(d) < 0.03 ? "Both cost about the same" : d > 0 ? `AgentMeter cost <b class="m">${Math.round(d * 100)}% less</b>` : `AgentMeter cost <b class="a">${Math.round(-d * 100)}% more</b>`;
  const time = Math.abs(s) < 0.3 ? "Both took about as long" : `AgentMeter was ${Math.abs(s).toFixed(1)} s ${s > 0 ? "slower" : "faster"}`;
  const why = a.redo ? " The stronger model had to answer again." : a.model !== b.model ? " They used different models." : a.notes.some((n) => n.text.startsWith("Shortened")) ? ` Same model, but AgentMeter sent ${a.tin < b.tin ? Math.round((1 - a.tin / b.tin) * 100) + "% less text" : "no less text"}.` : " Same model and nothing to shorten yet, so the difference is answer length and chance.";
  return `${cost}. ${time}.${why}`;
}
function turnHTML(t, i) {
  const sides = SIDES.filter((s) => t.a[s]);
  return `<article class="c-turn" data-turn="${i}"><div class="c-q"><span class="sr">You asked: </span>${esc(t.q)}</div>
    <div class="c-pair ${sides.length === 1 ? "one" : ""}">${sides.map((s) => `<section class="c-ans ${s}" data-side="${s}" aria-label="${SIDE_NAME[s]}">${sideHTML(s, t.a[s])}</section>`).join("")}</div>
    <div class="c-sum">${compareLine(t)}</div></article>`;
}
function chatHead() {
  const el = $("#c-tot"); if (!el) return;
  const both = (chatCur()?.turns || []).filter((t) => t.a.agentmeter && t.a.baseline);
  const sum = (s) => both.reduce((n, t) => n + (t.a[s].cost || 0), 0);
  el.innerHTML = both.length ? `<span>This chat</span><b class="m">AgentMeter ${money(sum("agentmeter"))}</b><b>Normal ${money(sum("baseline"))}</b>` : "";
  $("#mob-cost").textContent = "";
}
function chatFoot() {
  const el = $("#c-pay"); if (el) el.innerHTML = payLine();
  const b = $("#c-send"); if (!b) return;
  b.innerHTML = C.busy ? `<span class="sq"></span>` : `<svg class="i" viewBox="0 0 24 24"><path d="M12 19V5M6 11l6-6 6 6"/></svg>`;
  b.setAttribute("aria-label", C.busy ? "Stop" : "Send");
  b.classList.toggle("stop", !!C.busy);
}
const toEnd = () => window.scrollTo(0, document.documentElement.scrollHeight);
function renderChat(id) {
  C.cur = C.list.some((c) => c.id === id) ? id : null;
  const c = chatCur();
  document.title = (c ? c.title : "New chat") + " · AgentMeter";
  $("#wmain").innerHTML = `<div class="chat"><header class="c-head"><h1>${esc(c ? c.title : "New chat")}</h1><span class="sp"></span><div class="c-tot mono" id="c-tot"></div>
      <div class="c-model" role="radiogroup" aria-label="Model for the AgentMeter answer">${[["same", "Same model", "Both answers use " + (S.config.chat_strong || "the same model")], ["auto", "AgentMeter picks", "AgentMeter may start on the cheaper " + (S.config.chat_cheap || "model")]].map(([k, n, d]) => `<button type="button" role="radio" data-model="${k}" aria-checked="${C.model === k}" title="${esc(d)}">${n}</button>`).join("")}</div>
      <button class="toggle ${C.compare ? "on" : ""}" id="c-cmp" aria-pressed="${C.compare}" title="Also ask the model without AgentMeter">Compare with normal<span class="rd"></span></button></header>
    <div class="c-log" id="c-log">${c ? c.turns.map(turnHTML).join("") : `<div class="c-hello"><h2>Ask anything. See two answers.</h2>
      <p>Your question goes to the AI twice: once through AgentMeter and once the normal way, using the same model. Any saving shows up in longer chats, where AgentMeter sends less old text.</p>
      <div class="c-starts">${STARTERS.map(([k, q]) => `<button type="button" data-start="${esc(q)}"><small>${k}</small>${esc(q)}</button>`).join("")}</div></div>`}</div>
    <form class="c-form" id="c-form"><div class="c-box"><label for="c-in" class="sr">Your question</label><textarea id="c-in" rows="1" maxlength="4000" placeholder="Ask anything"></textarea><button class="c-send" id="c-send" type="submit"></button></div>
      <div class="c-foot"><span id="c-pay"></span><span>AI answers can be wrong. Check important facts.</span></div></form></div>`;
  const inp = $("#c-in");
  inp.addEventListener("input", () => { inp.style.height = "auto"; inp.style.height = Math.min(190, inp.scrollHeight) + "px"; });
  inp.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); if (!C.busy) chatAsk(inp.value.trim()); } });
  $("#c-form").addEventListener("submit", (e) => { e.preventDefault(); if (C.busy) C.busy.abort(); else chatAsk(inp.value.trim()); });
  $$("[data-start]").forEach((b) => b.addEventListener("click", () => chatAsk(b.dataset.start)));
  $("#c-cmp").addEventListener("click", (e) => { C.compare = !C.compare; e.currentTarget.classList.toggle("on", C.compare); e.currentTarget.setAttribute("aria-pressed", C.compare); });
  $$("[data-model]").forEach((b) => b.addEventListener("click", () => { C.model = b.dataset.model; $$("[data-model]").forEach((x) => x.setAttribute("aria-checked", x === b)); }));
  chatHead(); chatFoot();
  if (matchMedia("(pointer: fine)").matches) inp.focus({ preventScroll: true });
  if (c) toEnd();
}
function paintSide(c, i, side) {
  if (S.view !== "chat" || C.cur !== c.id) return;
  const art = $(`.c-turn[data-turn="${i}"]`); if (!art) return;
  const near = innerHeight + scrollY > document.documentElement.scrollHeight - 160;
  $(`[data-side="${side}"]`, art).innerHTML = sideHTML(side, c.turns[i].a[side]);
  $(".c-sum", art).innerHTML = compareLine(c.turns[i]);
  if (near) toEnd();
}

// ---- asking
async function chatConfig() { try { S.config = await (await fetch("/api/config")).json(); } catch (e) {} }
async function chatAsk(text) {
  if (!text || C.busy) return;
  const pay = chatPay();
  if ((pay === "own" && !keyLooksOk()) || (pay === "code" && !S.access.trim())) return chatPayModal();
  let c = chatCur();
  const past = (a) => (a?.state === "done" ? a.text.slice(0, 20000) : null);
  const body = { message: text, compare: C.compare, model: C.model, history: (c ? c.turns : []).slice(-60).map((t) => ({ q: t.q, agentmeter: past(t.a.agentmeter), baseline: past(t.a.baseline) })) };
  if (pay === "own") body.api_key = S.apiKey.trim();
  if (pay === "code") body.access_code = S.access.trim();
  const ctl = new AbortController(); C.busy = ctl; chatFoot();
  let r;
  try {
    r = await fetch("/api/chat", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body), signal: ctl.signal });
    if (!r.ok) {
      const d = (await r.json().catch(() => ({}))).detail;
      C.busy = null;
      if (d && d.code === "need_own_key") { await chatConfig(); C.pay = "own"; chatFoot(); toast(d.message, true); return chatPayModal(); }
      chatFoot(); return toast(typeof d === "string" ? d : "The server refused the question.", true);
    }
  } catch (e) { C.busy = null; chatFoot(); return ctl.signal.aborted ? undefined : toast("Could not reach the server.", true); }

  // Accepted: only now does the question join the conversation.
  const isNew = !c;
  if (isNew) { c = { id: Date.now().toString(36), title: text.length > 44 ? text.slice(0, 43) + "…" : text, turns: [] }; C.list.unshift(c); }
  const fresh = () => ({ state: "live", text: "", model: "", notes: [], cost: null });
  const turn = { q: text, a: { agentmeter: fresh() } };
  if (body.compare) turn.a.baseline = fresh();
  const i = c.turns.push(turn) - 1;
  if (S.view === "chat" && isNew && !C.cur) { history.replaceState(null, "", "#/chat/" + c.id); renderChat(c.id); }
  else if (S.view === "chat" && C.cur === c.id) { $("#c-log").insertAdjacentHTML("beforeend", turnHTML(turn, i)); $("#c-in").value = ""; $("#c-in").style.height = "auto"; toEnd(); }
  chatFoot(); renderSession();

  const dirty = new Set();
  const flush = setInterval(() => { dirty.forEach((s) => paintSide(c, i, s)); dirty.clear(); }, 60);
  const on = (e) => {
    const a = turn.a[e.side]; if (!a) return;
    if (e.type === "start") a.model = e.model;
    else if (e.type === "note") { a.checking = false; a.notes.push({ text: e.text, tone: e.tone }); }
    else if (e.type === "delta") a.text += e.text;
    else if (e.type === "checking") a.checking = true;
    else if (e.type === "restart") { a.text = ""; a.model = e.model; a.redo = true; }
    else if (e.type === "done") Object.assign(a, { state: "done", checking: false, text: e.text, model: e.model, cost: e.cost, ms: e.ms, first_ms: e.first_ms, tin: e.tokens_in, tout: e.tokens_out });
    else if (e.type === "error") Object.assign(a, { state: "error", checking: false, error: e.message, cost: e.cost || null });
    dirty.add(e.side);
  };
  try {
    const rd = r.body.getReader(), dec = new TextDecoder(); let buf = "";
    for (;;) {
      const { done, value } = await rd.read(); if (done) break;
      buf += dec.decode(value, { stream: true });
      let k; while ((k = buf.indexOf("\n\n")) >= 0) { const l = buf.slice(0, k); buf = buf.slice(k + 2); if (l.startsWith("data: ")) on(JSON.parse(l.slice(6))); }
    }
  } catch (e) { /* stopped or disconnected: handled below */ }
  clearInterval(flush);
  SIDES.forEach((s) => {
    const a = turn.a[s]; if (!a) return;
    if (a.state === "live") Object.assign(a, { state: "error", checking: false, error: ctl.signal.aborted ? "You stopped this answer." : "The connection dropped before this answer finished." });
    paintSide(c, i, s);
  });
  C.busy = null; chatSave(); await chatConfig(); chatHead(); chatFoot();
}
function chatLinks() {
  return C.list.slice(0, 8).map((c) => `<a class="nav hist ${S.view === "chat" && C.cur === c.id ? "active" : ""}" href="#/chat/${c.id}"><span>${esc(c.title)}</span></a>`).join("");
}

chatLoad();
document.addEventListener("click", (e) => {
  if (e.target.closest("[data-chatpay]")) return chatPayModal();
  const cc = e.target.closest("[data-copycode]"), ca = e.target.closest("[data-copyans]");
  const copy = (t) => navigator.clipboard.writeText(t).then(() => toast("Copied."), () => toast("Could not copy.", true));
  if (cc) return copy($("pre", cc.closest(".codebox")).textContent);
  if (ca) return copy(chatCur().turns[+ca.closest(".c-turn").dataset.turn].a[ca.dataset.copyans].text);
  // "New chat" while a new chat is already open changes no hash, so clear the box and focus it.
  if (e.target.closest('a[href="#/chat"]') && location.hash === "#/chat") { const n = $("#c-in"); if (n) { n.value = ""; n.focus(); } }
});
