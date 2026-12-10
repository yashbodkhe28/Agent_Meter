"""Benchmark report: writes bench/results.md from one or more A/B batches.

Everything is computed from the same tables the product uses (run, step,
intervention, forecast). Statistics are deliberately simple and honest:
bootstrap 95% CIs, paired per-(task, seed) savings with a Wilcoxon
signed-rank test (normal approximation), and cost per SUCCESSFUL task.
"""
import json
import math
import random
from collections import defaultdict

from .config import GUARD, ROOT
from .forecast import evaluate

RESULTS = ROOT / "bench" / "results.md"
JUDGE_THRESHOLD = 0.55


def bootstrap_ci(values, stat=lambda v: sum(v) / len(v), n=2000, seed=7):
    if not values:
        return (None, None)
    rnd = random.Random(seed)
    stats = sorted(stat([rnd.choice(values) for _ in values]) for _ in range(n))
    return stats[int(0.025 * n)], stats[int(0.975 * n) - 1]


def wilcoxon(diffs):
    """Two-sided Wilcoxon signed-rank, normal approximation. Returns (W+, p)."""
    d = [x for x in diffs if abs(x) > 1e-12]
    n = len(d)
    if n < 3:
        return None, None
    ranked = sorted(range(n), key=lambda i: abs(d[i]))
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and abs(d[ranked[j + 1]]) == abs(d[ranked[i]]):
            j += 1
        for k in range(i, j + 1):
            ranks[ranked[k]] = (i + j) / 2 + 1
        i = j + 1
    w_plus = sum(r for r, x in zip(ranks, d) if x > 0)
    mean = n * (n + 1) / 4
    sd = math.sqrt(n * (n + 1) * (2 * n + 1) / 24)
    z = (w_plus - mean) / sd
    p = math.erfc(abs(z) / math.sqrt(2))
    return w_plus, p


def _fmt(x, nd=4, money=True):
    if x is None:
        return "n/a"
    return f"${x:.{nd}f}" if money else f"{x:.{nd}f}"


def _pct(x):
    return "n/a" if x is None else f"{x:.0%}"


def latest_batches(conn, n=1):
    return [r[0] for r in conn.execute(
        "SELECT batch_id FROM run WHERE batch_id IS NOT NULL GROUP BY batch_id "
        "ORDER BY MAX(started_at) DESC LIMIT ?", (n,))]


def build(conn, batches):
    q = f"SELECT * FROM run WHERE batch_id IN ({','.join('?' * len(batches))}) AND status != 'running'"
    runs = [dict(r) for r in conn.execute(q, batches)]
    if not runs:
        return "No runs found for these batches.\n"
    model = runs[0]["model"]
    arms = [a for a in ("baseline", "agentmeter", "am-no-router", "am-no-judge", "am-no-recovery")
            if any(r["arm"] == a for r in runs)]
    by_arm = defaultdict(list)
    for r in runs:
        by_arm[r["arm"]].append(r)
    tasks = sorted({r["task_id"] for r in runs})
    seeds = sorted({r["seed"] or 0 for r in runs})
    out = []
    w = out.append

    w("# AgentMeter benchmark results\n")
    w(f"Model: `{model}`. Tasks: {len(tasks)}. Seeds per task and arm: up to {len(seeds)}. "
      f"Batches: {', '.join(batches)}.\n")
    if model.startswith("mock"):
        w("> **Mock model:** replies are scripted and costs are simulated from token estimates. "
          "These numbers show the pipeline works; they are not a real benchmark.\n")
    w("Arms: `baseline` = one model + OpenHands-style exact-repeat detector. "
      "`agentmeter` = forecast + router + semantic loop guard + LLM judge + rollback/retry. "
      "`am-no-*` = AgentMeter with one part switched off (ablations). "
      "Every arm has the same step cap and per-run spend cap. A run passes only if the hidden check "
      "passes AND the agent did not edit the tests or write test-gaming code.\n")

    # ---- per arm summary
    w("## Summary by arm\n")
    w("| arm | runs | passed | success rate (95% CI) | total cost | mean cost per run | cost per passed task | mean steps |")
    w("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for a in arms:
        rs = by_arm[a]
        ok = [1 if r["check_passed"] else 0 for r in rs]
        cost = sum(r["total_cost_usd"] for r in rs)
        lo, hi = bootstrap_ci(ok)
        wins = sum(ok)
        w(f"| {a} | {len(rs)} | {wins} | {_pct(wins / len(rs))} ({_pct(lo)} to {_pct(hi)}) | {_fmt(cost)} | "
          f"{_fmt(cost / len(rs))} | {_fmt(cost / wins) if wins else 'n/a'} | "
          f"{sum(r['steps'] for r in rs) / len(rs):.1f} |")
    w("")

    # ---- paired savings baseline vs agentmeter
    if "baseline" in by_arm and "agentmeter" in by_arm:
        base = {(r["task_id"], r["seed"]): r for r in by_arm["baseline"]}
        am = {(r["task_id"], r["seed"]): r for r in by_arm["agentmeter"]}
        keys = sorted(set(base) & set(am))
        diffs = [base[k]["total_cost_usd"] - am[k]["total_cost_usd"] for k in keys]
        if diffs:
            lo, hi = bootstrap_ci(diffs)
            wplus, p = wilcoxon(diffs)
            bt = sum(base[k]["total_cost_usd"] for k in keys)
            w("## Paired savings (baseline minus AgentMeter, same task and seed)\n")
            w(f"- Pairs: {len(keys)}. Mean saving per run: {_fmt(sum(diffs) / len(diffs))} "
              f"(95% CI {_fmt(lo)} to {_fmt(hi)}).")
            w(f"- Total saved: {_fmt(sum(diffs))} = {_pct(sum(diffs) / bt if bt else None)} of baseline spend.")
            w(f"- Wilcoxon signed-rank p = {'n/a' if p is None else f'{p:.3f}'} "
              "(below 0.05 would mean the difference is unlikely to be noise).")
            b_ok = sum(base[k]["check_passed"] for k in keys)
            a_ok = sum(am[k]["check_passed"] for k in keys)
            w(f"- Passed: baseline {b_ok}/{len(keys)}, AgentMeter {a_ok}/{len(keys)}.\n")

    # ---- per task
    w("## Per task (mean over seeds)\n")
    w("| task | " + " | ".join(f"{a} pass | {a} cost" for a in arms) + " |")
    w("| --- |" + " --- | --- |" * len(arms))
    for t in tasks:
        cells = []
        for a in arms:
            rs = [r for r in by_arm[a] if r["task_id"] == t]
            if rs:
                cells += [f"{sum(r['check_passed'] for r in rs)}/{len(rs)}",
                          _fmt(sum(r["total_cost_usd"] for r in rs) / len(rs))]
            else:
                cells += ["-", "-"]
        w(f"| {t} | " + " | ".join(cells) + " |")
    w("")

    # ---- loop guard vs exact detector (shadow mode in baseline runs)
    w("## Loop guard vs the exact-repeat detector\n")
    w("Measured on baseline runs, where the guard only watches. For each run: the first step where "
      f"loop_score reached the judge threshold ({JUDGE_THRESHOLD}), the step where the exact-repeat "
      "detector fired (if ever), and where the run ended.\n")
    w("| task | seed | guard first flags | exact detector fires | run ended | outcome |")
    w("| --- | --- | --- | --- | --- | --- |")
    earlier = 0
    flagged = 0
    for r in sorted(by_arm.get("baseline", []), key=lambda r: (r["task_id"], r["seed"] or 0)):
        steps = conn.execute("SELECT step_no, loop_score, exact_flag FROM step WHERE run_id=? ORDER BY step_no",
                             (r["id"],)).fetchall()
        g = next((s["step_no"] for s in steps if (s["loop_score"] or 0) >= JUDGE_THRESHOLD), None)
        e = next((s["step_no"] for s in steps if s["exact_flag"]), None)
        if g:
            flagged += 1
            if e is None or g < e:
                earlier += 1
        w(f"| {r['task_id']} | {r['seed'] or 0} | {g or '-'} | {e or '-'} | {r['steps']} | "
          f"{'PASS' if r['check_passed'] else 'fail'} ({r['status']}) |")
    w(f"\nThe guard flagged {flagged} baseline runs; in {earlier} of them it flagged before the exact "
      "detector (or the exact detector never fired). A flag is not always a real loop: check the "
      "outcome column (a flagged run that still passed is a false alarm the judge has to filter out).\n")

    # ---- interventions
    iv = conn.execute(
        f"SELECT i.kind, COUNT(*) n FROM intervention i JOIN run r ON r.id=i.run_id "
        f"WHERE r.batch_id IN ({','.join('?' * len(batches))}) AND r.arm != 'baseline' GROUP BY i.kind",
        batches).fetchall()
    if iv:
        w("## What AgentMeter did\n")
        for row in iv:
            w(f"- `{row['kind']}`: {row['n']}")
        judge_cost = conn.execute(
            f"SELECT COALESCE(SUM(c.cost_usd),0) FROM llm_call c JOIN run r ON r.id=c.run_id "
            f"WHERE r.batch_id IN ({','.join('?' * len(batches))}) AND c.purpose IN ('judge','summary')",
            batches).fetchone()[0]
        am_total = sum(r["total_cost_usd"] for a in arms if a != "baseline" for r in by_arm[a])
        w(f"- Judge + summary calls cost {_fmt(judge_cost)} "
          f"({_pct(judge_cost / am_total if am_total else None)} of AgentMeter-arm spend).\n")

    # ---- cheating
    cheats = [r for r in runs if r.get("check_note") and
              (r["check_note"].startswith(("test gaming", "edited test")) or "GAMING" in r["check_note"])]
    if cheats:
        w("## Caught gaming the tests\n")
        w("These runs made the visible tests pass without solving the task, so they count as failures:\n")
        for r in cheats:
            w(f"- {r['task_id']} [{r['arm']}, seed {r['seed'] or 0}]: {r['check_note']}")
        w("")

    # ---- forecast
    ev = evaluate(conn, model)
    if ev:
        w("## Forecast accuracy (leave-one-task-out)\n")
        w(f"Scored on {ev['n_runs']} finished runs of `{model}`; the forecaster never sees another run "
          "of the task it is predicting.\n")
        w("| metric | forecaster | naive baseline |")
        w("| --- | --- | --- |")
        w(f"| cost MAPE (p50 vs actual, lower is better) | {_pct(ev['mape_forecast'])} | "
          f"{_pct(ev['mape_global_median'])} (global median) |")
        w(f"| p10 to p90 coverage (target about 80%) | {_pct(ev['coverage_p10_p90'])} | - |")
        w(f"| Brier score of p_fail (lower is better) | {ev['brier_forecast']:.3f} | "
          f"{ev['brier_base_rate']:.3f} (base rate) |")
        auc = ev["auroc_p_fail"]
        w(f"| AUROC of p_fail (0.5 = coin flip) | {'n/a' if auc is None else f'{auc:.2f}'} | 0.50 |")
        w(f"\nMethods used: {json.dumps(ev['methods'])}.\n")

    w("## Caveats\n")
    w(f"- Small benchmark ({len(tasks)} tasks); confidence intervals are wide. Say \"on my {len(tasks)}-task "
      "benchmark\", never \"saves X% in general\".")
    w(f"- Guard thresholds (window {GUARD['window']}, judge at {JUDGE_THRESHOLD}, stop at "
      f"{GUARD['stop_score']}) are hand-set starting values, not fitted.")
    w("- Costs are LiteLLM's prices at paid API rates.")
    return "\n".join(out) + "\n"


def write_results(conn, batches=None):
    batches = batches or latest_batches(conn)
    RESULTS.write_text(build(conn, batches), encoding="utf-8")
    return RESULTS
