"""AgentMeter dashboard.

Run:  streamlit run app_streamlit.py
"""
import json

import pandas as pd
import streamlit as st

from agentmeter.config import GUARD
from agentmeter.db import connect
from agentmeter.forecast import evaluate, forecast, past_runs

st.set_page_config(page_title="AgentMeter", layout="wide")
conn = connect()

st.title("AgentMeter")
st.caption("Forecasts what an AI coding agent will cost, catches it looping, rolls back and retries, "
           "and proves the savings with an A/B benchmark.")

runs = pd.read_sql_query("SELECT * FROM run WHERE status != 'running' ORDER BY started_at DESC", conn)
if runs.empty:
    st.info("No runs yet. In a terminal run:  python -m agentmeter ab")
    st.stop()

batches = runs.dropna(subset=["batch_id"]).groupby("batch_id").agg(
    model=("model", "first"), started=("started_at", "min"), n=("id", "count")).sort_values("started", ascending=False)
batch_labels = {b: f"{b} · {r.model} · {r.n} runs" for b, r in batches.iterrows()}
picked = st.sidebar.multiselect("A/B batches", list(batch_labels), default=list(batch_labels)[:1],
                                format_func=batch_labels.get)
b = runs[runs["batch_id"].isin(picked)] if picked else runs.iloc[0:0]

tab_ab, tab_run, tab_fc = st.tabs(["Benchmark", "Run detail", "Forecast"])

# ---- Benchmark --------------------------------------------------------------------
with tab_ab:
    if b.empty:
        st.info("Pick one or more A/B batches in the sidebar.")
    else:
        if str(b["model"].iloc[0]).startswith("mock"):
            st.warning("Mock model: replies are scripted and costs are simulated. "
                       "Use --model with a real model for real numbers.")
        arms = [a for a in ["baseline", "agentmeter", "am-no-router", "am-no-judge", "am-no-recovery"]
                if a in set(b["arm"])]
        summary = []
        for a in arms:
            x = b[b["arm"] == a]
            passed = int(x["check_passed"].sum())
            cost = x["total_cost_usd"].sum()
            summary.append({"arm": a, "runs": len(x), "passed": passed,
                            "success rate": f"{passed / len(x):.0%}", "total cost $": round(cost, 4),
                            "cost per passed task $": round(cost / passed, 4) if passed else None,
                            "mean steps": round(x["steps"].mean(), 1)})
        cols = st.columns(len(arms))
        for c, s in zip(cols, summary):
            c.metric(s["arm"], f"{s['passed']}/{s['runs']} passed", f"${s['total cost $']:.4f}",
                     delta_color="off")
        base = b[b["arm"] == "baseline"]["total_cost_usd"].sum()
        am = b[b["arm"] == "agentmeter"]["total_cost_usd"].sum()
        if base > 0 and "agentmeter" in arms:
            msg = (f"AgentMeter spent ${am:.4f} vs baseline ${base:.4f}: "
                   f"{(base - am) / base:+.0%} saved.")
            (st.success if am < base else st.error)(msg)
        st.dataframe(pd.DataFrame(summary), hide_index=True, use_container_width=True)

        st.subheader("Mean cost per task")
        pivot = b.pivot_table(index="task_id", columns="arm", values="total_cost_usd", aggfunc="mean")
        st.bar_chart(pivot, stack=False)

        cheats = b[b["check_note"].fillna("").str.contains(r"^(?:test gaming|edited test)|GAMING", regex=True)]
        if not cheats.empty:
            st.subheader("Caught gaming the tests")
            st.dataframe(cheats[["task_id", "arm", "seed", "check_note"]], hide_index=True,
                         use_container_width=True)

        st.subheader("All runs")
        st.dataframe(b[["task_id", "arm", "seed", "check_passed", "steps", "total_tokens", "total_cost_usd",
                        "restarts", "status", "stop_reason", "check_note"]],
                     hide_index=True, use_container_width=True)

# ---- Run detail -----------------------------------------------------------------
with tab_run:
    pool = b if not b.empty else runs
    labels = {r.id: f"{r.task_id} [{r.arm}, seed {int(r.seed or 0)}] {r.status} ${r.total_cost_usd:.4f}"
              for r in pool.itertuples()}
    run_id = st.selectbox("Run", list(labels), format_func=labels.get)
    run = runs[runs["id"] == run_id].iloc[0]
    steps = pd.read_sql_query("SELECT * FROM step WHERE run_id=? ORDER BY step_no", conn, params=(run_id,))
    inter = pd.read_sql_query("SELECT * FROM intervention WHERE run_id=? ORDER BY id", conn, params=(run_id,))
    fc = pd.read_sql_query("SELECT * FROM forecast WHERE run_id=?", conn, params=(run_id,))
    calls = pd.read_sql_query("SELECT purpose, model, SUM(cost_usd) cost, COUNT(*) calls FROM llm_call "
                              "WHERE run_id=? GROUP BY purpose, model", conn, params=(run_id,))

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Outcome", "PASS" if run.check_passed else "fail", run.status, delta_color="off")
    c2.metric("Actual cost", f"${run.total_cost_usd:.4f}")
    if not fc.empty and fc["p50_cost"].iloc[0] is not None and not pd.isna(fc["p50_cost"].iloc[0]):
        f = fc.iloc[0]
        c3.metric("Forecast p50 / p90", f"${f.p50_cost:.4f}", f"p90 ${f.p90_cost:.4f}", delta_color="off")
        c4.metric("Forecast failure risk", f"{f.p_fail:.0%}", f.method, delta_color="off")
    st.caption(f"Stop reason: {run.stop_reason} · Check: {run.check_note or '-'}")

    if steps.empty:
        st.info("This run has no steps.")
    else:
        sig = pd.DataFrame([json.loads(s) if s else {} for s in steps["signals"]])
        steps = pd.concat([steps, sig.add_prefix("sig_")], axis=1)
        steps["cumulative cost"] = steps["cost_usd"].cumsum()
        g1, g2 = st.columns(2)
        with g1:
            st.markdown("**Cumulative cost (USD)**")
            cc = steps.set_index("step_no")[["cumulative cost"]].copy()
            if not fc.empty and not pd.isna(fc["p90_cost"].iloc[0]):
                cc["forecast p90"] = fc["p90_cost"].iloc[0]
            st.line_chart(cc)
        with g2:
            st.markdown(f"**Loop score** (judge at 0.55, v0 stop at {GUARD['stop_score']})")
            ls = steps.set_index("step_no")[["loop_score"]].copy()
            ls["judge threshold"] = 0.55
            st.line_chart(ls)

        for r in inter.itertuples():
            icon = {"hint": "💡", "restart": "↩️", "loop_stop": "🛑", "budget_stop": "💸", "exact_stop": "🔁"}.get(r.kind, "•")
            with st.expander(f"{icon} Step {r.step_no}: {r.kind} · {r.reason[:120]}"):
                if r.detail:
                    try:
                        st.json(json.loads(r.detail))
                    except Exception:
                        st.text(r.detail)
        cols = [c for c in ["step_no", "kind", "sig_tier", "tests_passed", "tests_total", "cost_usd", "loop_score",
                            "sig_judge", "sig_err_rep", "sig_diff_rep", "sig_no_progress", "sig_burn",
                            "exact_flag", "error_sig"] if c in steps.columns]
        st.dataframe(steps[cols], hide_index=True, use_container_width=True)
        if not calls.empty:
            st.markdown("**Spend by purpose and model**")
            st.dataframe(calls, hide_index=True)
        with st.expander("Actions and observations"):
            for s in steps.itertuples():
                st.markdown(f"**Step {s.step_no} ({s.kind})**")
                st.code(s.action or "", language="bash")
                st.text((s.observation or "")[:1500])

# ---- Forecast ---------------------------------------------------------------------
with tab_fc:
    models = sorted(runs["model"].dropna().unique())
    m = st.selectbox("Model", models, index=models.index("gpt-5-mini") if "gpt-5-mini" in models else 0)
    st.subheader("Forecast a new task")
    text = st.text_area("Paste a task prompt", "Add Google login to my FastAPI app and keep the tests passing.")
    if text.strip():
        f = forecast(text, past_runs(conn, m))
        a, b2, c = st.columns(3)
        a.metric("p50 cost", "n/a" if f["p50_cost"] is None else f"${f['p50_cost']:.4f}")
        b2.metric("p90 cost", "n/a" if f["p90_cost"] is None else f"${f['p90_cost']:.4f}")
        c.metric("failure risk", f"{f['p_fail']:.0%}")
        st.caption(f["rationale"])
        if f["neighbors"]:
            st.markdown("Most similar past runs")
            st.dataframe(pd.DataFrame(f["neighbors"]), hide_index=True)

    st.subheader("Forecast vs actual")
    fa = pd.read_sql_query("SELECT f.*, r.task_id, r.arm FROM forecast f JOIN run r ON r.id=f.run_id "
                           "WHERE r.model=? AND f.actual_cost IS NOT NULL AND f.p50_cost IS NOT NULL", conn, params=(m,))
    if fa.empty:
        st.info("No scored forecasts yet.")
    else:
        st.scatter_chart(fa, x="p50_cost", y="actual_cost", color="arm")
        ev = evaluate(conn, m)
        if ev:
            st.markdown("**Leave-one-task-out accuracy** (the forecaster never sees another run of the same task)")
            st.dataframe(pd.DataFrame([
                {"metric": "cost MAPE", "forecaster": f"{ev['mape_forecast']:.0%}",
                 "naive baseline": f"{ev['mape_global_median']:.0%} (global median)"},
                {"metric": "p10-p90 coverage", "forecaster": f"{ev['coverage_p10_p90']:.0%}", "naive baseline": "target 80%"},
                {"metric": "Brier (p_fail)", "forecaster": f"{ev['brier_forecast']:.3f}",
                 "naive baseline": f"{ev['brier_base_rate']:.3f} (base rate)"},
                {"metric": "AUROC (p_fail)", "forecaster": "n/a" if ev["auroc_p_fail"] is None else f"{ev['auroc_p_fail']:.2f}",
                 "naive baseline": "0.50"},
            ]), hide_index=True)
