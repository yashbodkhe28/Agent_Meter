"""Export benchmark numbers for the web app (read-only on the harness data).

Reads data/agentmeter.db (opened read-only) and bench/results*.md, and writes:
- web/static/results.json   numbers for the Results page
- web/data/forecast_seed.json   finished benchmark runs, so the live forecaster has history

Run it again whenever new benchmark batches finish:
    python web/export_results.py
"""
import json
import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = Path(__file__).resolve().parent
DB = ROOT / "data" / "agentmeter.db"

# The batches the README reports as the headline results.
HEADLINE = {"own": "bda82cfa", "openhands": "cbf0c50c"}
ABLATION = "6be2155d"
GAMING = re.compile(r"gaming|edited test", re.I)


def ro_connect():
    conn = sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def arm_summary(conn, batch_ids):
    q = ",".join("?" * len(batch_ids))
    rows = conn.execute(f"SELECT * FROM run WHERE batch_id IN ({q})", batch_ids).fetchall()
    out = {}
    for r in rows:
        a = out.setdefault(r["arm"], {"runs": 0, "passed": 0, "cost": 0.0, "steps": 0, "gaming_caught": 0})
        a["runs"] += 1
        a["passed"] += int(bool(r["check_passed"]))
        a["cost"] += r["total_cost_usd"] or 0
        a["steps"] += r["steps"] or 0
        a["gaming_caught"] += int(bool(GAMING.search(r["check_note"] or "")))
    for a in out.values():
        a["cost"] = round(a["cost"], 4)
        a["mean_steps"] = round(a.pop("steps") / max(a["runs"], 1), 1)
        a["cost_per_pass"] = round(a["cost"] / a["passed"], 4) if a["passed"] else None
    return out


def per_task(conn, batch_ids):
    q = ",".join("?" * len(batch_ids))
    rows = conn.execute(f"SELECT task_id, arm, check_passed, total_cost_usd FROM run "
                        f"WHERE batch_id IN ({q}) AND arm IN ('baseline','agentmeter')", batch_ids).fetchall()
    tasks = {}
    for r in rows:
        t = tasks.setdefault(r["task_id"], {}).setdefault(r["arm"], {"runs": 0, "passed": 0, "cost": 0.0})
        t["runs"] += 1
        t["passed"] += int(bool(r["check_passed"]))
        t["cost"] += r["total_cost_usd"] or 0
    return [{"task": k, **{arm: {"passed": v["passed"], "runs": v["runs"], "mean_cost": round(v["cost"] / v["runs"], 4)}
                           for arm, v in arms.items()}} for k, arms in sorted(tasks.items())]


def gaming_list(conn, batch_ids):
    q = ",".join("?" * len(batch_ids))
    rows = conn.execute(f"SELECT task_id, arm, seed, check_note FROM run WHERE batch_id IN ({q}) "
                        f"ORDER BY task_id, arm", batch_ids).fetchall()
    return [{"task": r["task_id"], "arm": r["arm"], "seed": r["seed"], "note": r["check_note"]}
            for r in rows if GAMING.search(r["check_note"] or "")]


def stats_from_md(path):
    if not path.exists():
        return {}
    text = path.read_text(encoding="utf-8")
    out = {}
    m = re.search(r"Total saved: \$(-?[\d.]+) = (-?\d+)% of baseline", text)
    if m:
        out["total_saved_usd"], out["saved_pct"] = float(m.group(1)), int(m.group(2))
    m = re.search(r"Wilcoxon signed-rank p = ([\d.]+)", text)
    if m:
        out["wilcoxon_p"] = float(m.group(1))
    m = re.search(r"Mean saving per run: \$(-?[\d.]+) \(95% CI \$(-?[\d.]+) to \$(-?[\d.]+)\)", text)
    if m:
        out["mean_saving"], out["ci_low"], out["ci_high"] = map(float, m.groups())
    rows = dict(re.findall(r"\| (cost MAPE|AUROC of p_fail|Brier score of p_fail)[^|]*\| ([^|]+) \|", text))
    if rows:
        out["forecast"] = {k: v.strip() for k, v in rows.items()}
    return out


def all_batches(conn):
    rows = conn.execute(
        "SELECT batch_id, model, COUNT(*) n, MIN(started_at) started, "
        "SUM(CASE WHEN status='running' THEN 1 ELSE 0 END) running "
        "FROM run WHERE batch_id IS NOT NULL AND model NOT LIKE 'mock%' "
        "GROUP BY batch_id ORDER BY started").fetchall()
    out = []
    for r in rows:
        out.append({"batch": r["batch_id"], "model": r["model"], "runs": r["n"], "started": r["started"],
                    "in_progress": bool(r["running"]), "headline": r["batch_id"] in HEADLINE.values(),
                    "arms": arm_summary(conn, [r["batch_id"]])})
    return out


def forecast_seed(conn):
    keep = ("id", "task_id", "arm", "model", "prompt", "status", "check_passed",
            "total_cost_usd", "total_tokens", "steps", "started_at", "ended_at")
    rows = conn.execute("SELECT * FROM run WHERE status IN ('finished','max_steps','killed_loop','stuck_exact',"
                        "'budget_stop') AND model IN ('gpt-5-mini','mock-strong') "
                        "AND arm IN ('baseline','agentmeter')").fetchall()
    return [{k: r[k] for k in keep} for r in rows]


def replays(conn, batch):
    """Every run of the headline batch, step by step, so the site can replay real runs for free."""
    out = {}
    runs = conn.execute("SELECT * FROM run WHERE batch_id=? AND arm IN ('baseline','agentmeter') "
                        "ORDER BY task_id, seed", (batch,)).fetchall()
    for r in runs:
        key = f"{r['task_id']}:{r['seed'] or 0}"
        steps = []
        for s in conn.execute("SELECT * FROM step WHERE run_id=? ORDER BY step_no", (r["id"],)).fetchall():
            sig = json.loads(s["signals"]) if s["signals"] else {}
            steps.append({"step": s["step_no"], "kind": s["kind"], "model": s["model"],
                          "cost": round(s["cost_usd"] or 0, 6), "loop_score": s["loop_score"],
                          "tests": [s["tests_passed"], s["tests_total"]],
                          "action": (s["action"] or "")[:1200], "observation": (s["observation"] or "")[:800],
                          "error": s["error_sig"] or "", "exact_flag": s["exact_flag"],
                          "judge": sig.get("judge"), "tier": sig.get("tier")})
        ivs = [{"step": i["step_no"], "kind": i["kind"], "reason": i["reason"]}
               for i in conn.execute("SELECT * FROM intervention WHERE run_id=? ORDER BY id", (r["id"],))]
        total = conn.execute("SELECT COALESCE(SUM(cost_usd),0), COALESCE(SUM(prompt_tokens+completion_tokens),0), "
                             "COUNT(*) FROM llm_call WHERE run_id=?", (r["id"],)).fetchone()
        fc = conn.execute("SELECT * FROM forecast WHERE run_id=?", (r["id"],)).fetchone()
        rep = out.setdefault(key, {"task": r["task_id"], "seed": r["seed"] or 0, "model": r["model"],
                                   "prompt": r["prompt"], "arms": {}})
        rep["arms"][r["arm"]] = {
            "status": r["status"], "reason": r["stop_reason"], "model": r["model"],
            "cost": round(total[0], 6), "tokens": total[1], "llm_calls": total[2],
            "check_passed": bool(r["check_passed"]), "check_note": r["check_note"] or "",
            "steps": steps, "interventions": ivs,
            "forecast": {"p50": fc["p50_cost"], "p90": fc["p90_cost"], "p_fail": fc["p_fail"],
                         "method": fc["method"]} if fc else None}
    return out


def main():
    conn = ro_connect()
    (WEB / "static").mkdir(exist_ok=True)
    rep = replays(conn, HEADLINE["own"])
    (WEB / "static" / "replays.json").write_text(json.dumps(rep), encoding="utf-8")
    print(f"wrote replays.json ({len(rep)} recorded task runs)")
    results = {
        "headline": {
            "own": {"batch": HEADLINE["own"], "model": "gpt-5-mini", "tasks": 9, "seeds": 2,
                    "arms": arm_summary(conn, [HEADLINE["own"]]),
                    "stats": stats_from_md(ROOT / "bench" / "results.md"),
                    "per_task": per_task(conn, [HEADLINE["own"]])},
            "openhands": {"batch": HEADLINE["openhands"], "model": "gpt-5-mini (OpenHands SDK)", "tasks": 9,
                          "seeds": 1, "arms": arm_summary(conn, [HEADLINE["openhands"]]),
                          "stats": stats_from_md(ROOT / "bench" / "results_openhands.md")},
            "ablation": {"batch": ABLATION, "arms": arm_summary(conn, [ABLATION])},
        },
        "gaming": gaming_list(conn, [HEADLINE["own"], HEADLINE["openhands"], ABLATION]),
        "batches": all_batches(conn),
    }
    (WEB / "static").mkdir(exist_ok=True)
    (WEB / "static" / "results.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    (WEB / "data").mkdir(exist_ok=True)
    seed = forecast_seed(conn)
    (WEB / "data" / "forecast_seed.json").write_text(json.dumps(seed), encoding="utf-8")
    print(f"wrote results.json ({len(results['batches'])} batches) and forecast_seed.json ({len(seed)} runs)")


if __name__ == "__main__":
    main()
