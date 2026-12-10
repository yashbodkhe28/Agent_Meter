"""Command line: python -m agentmeter <command>

  tasks                         list benchmark tasks
  run <task> [--arm A]          run one task in one arm
  ab [--tasks t1,t2]            run every task in both arms, print the A/B table
  report [--batch ID]           print the A/B table of the latest (or given) batch

Add --model <litellm-model-name> to use a real model instead of the free mock,
for example --model anthropic/claude-haiku-4-5 (needs `pip install litellm`
and an API key in your environment).
"""
import argparse
import os
import sys
import uuid

from .config import TASKS_DIR
from .db import connect
from .orchestrator import run_task

from .orchestrator import ARMS_OFF

ARMS = tuple(ARMS_OFF)
DEFAULT_ARMS = ("baseline", "agentmeter")


def _runner(agent):
    if agent == "openhands":
        from .adapters.openhands import run_task_openhands
        return run_task_openhands
    return run_task


def load_dotenv():
    """Read KEY=VALUE lines from .env in the repo root (git-ignored) into the environment."""
    env_file = TASKS_DIR.parent.parent / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def list_tasks(model="real"):
    """All tasks; in mock mode only tasks that have a scripted mock_replies.txt."""
    return sorted(p.name for p in TASKS_DIR.iterdir() if (p / "prompt.md").exists()
                  and (not model.startswith("mock") or (p / "mock_replies.txt").exists()))


def _progress(step_no, kind, score, passed, total, cost):
    bar = "#" * int(score * 20)
    print(f"    step {step_no:>2} {kind:<8} tests {passed}/{total}  cost ${cost:.4f}  loop {score:.2f} {bar}")


def print_report(conn, batch_id=None):
    if batch_id is None:
        row = conn.execute("SELECT batch_id FROM run WHERE batch_id IS NOT NULL "
                           "ORDER BY started_at DESC LIMIT 1").fetchone()
        if not row:
            print("No A/B batches yet. Run: python -m agentmeter ab")
            return
        batch_id = row[0]
    rows = conn.execute("SELECT * FROM run WHERE batch_id=? ORDER BY task_id, arm DESC",
                        (batch_id,)).fetchall()
    model = rows[0]["model"] if rows else "?"
    print(f"\nA/B batch {batch_id}  (model: {model})")
    if model.startswith("mock"):
        print("NOTE: mock model -> replies are scripted and costs are SIMULATED from token estimates.")
    hdr = f"{'task':<24}{'arm':<16}{'seed':>4} {'check':<7}{'steps':>6}{'tokens':>9}{'cost $':>10}  status"
    print(hdr)
    print("-" * len(hdr) + "-" * 14)
    for r in rows:
        print(f"{r['task_id']:<24}{r['arm']:<16}{r['seed'] or 0:>4} {'PASS' if r['check_passed'] else 'fail':<7}"
              f"{r['steps']:>6}{r['total_tokens']:>9}{r['total_cost_usd']:>10.4f}  {r['status']}")
    print()
    totals = {}
    for arm in [x for x in ARMS if any(r["arm"] == x for r in rows)]:
        rs = [r for r in rows if r["arm"] == arm]
        if not rs:
            continue
        cost = sum(r["total_cost_usd"] for r in rs)
        wins = sum(r["check_passed"] for r in rs)
        totals[arm] = cost
        per_success = f"${cost / wins:.4f}" if wins else "n/a"
        print(f"{arm:<16} passed {wins}/{len(rs)}   total ${cost:.4f}   cost per passed task {per_success}")
    if totals.get("baseline") and "agentmeter" in totals:
        saved = totals["baseline"] - totals["agentmeter"]
        print(f"\nAgentMeter saved ${saved:.4f} ({saved / totals['baseline']:.0%} of baseline spend)")


def main(argv=None):
    p = argparse.ArgumentParser(prog="agentmeter", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("tasks")
    r = sub.add_parser("run")
    r.add_argument("task")
    r.add_argument("--arm", choices=ARMS, default="agentmeter")
    r.add_argument("--model", default="mock")
    r.add_argument("--agent", choices=("native", "openhands"), default="native")
    ab = sub.add_parser("ab")
    ab.add_argument("--agent", choices=("native", "openhands"), default="native")
    ab.add_argument("--tasks", default="all")
    ab.add_argument("--model", default="mock")
    ab.add_argument("--arms", default=",".join(DEFAULT_ARMS),
                    help="comma list from: " + ", ".join(ARMS))
    ab.add_argument("--seeds", type=int, default=1, help="repeats per task and arm")
    rep = sub.add_parser("report")
    rep.add_argument("--batch")
    fc = sub.add_parser("forecast", help="forecast a prompt, or score forecast accuracy")
    fc.add_argument("prompt", nargs="?")
    fc.add_argument("--model", default="gpt-5-mini")
    rs = sub.add_parser("rescore", help="re-run the checks on finished runs (after a check changes)")
    rs.add_argument("--task", default=None)
    res = sub.add_parser("results", help="write bench/results.md for one or more batches")
    res.add_argument("--batch", action="append", help="batch id (repeatable); default: latest")
    a = p.parse_args(argv)
    load_dotenv()

    conn = connect()
    if a.cmd == "tasks":
        for t in list_tasks():
            print(t)
    elif a.cmd == "run":
        print(f"Running {a.task} [{a.arm}] with {a.model}")
        run_id = _runner(a.agent)(conn, a.task, a.arm, a.model, on_step=_progress)
        r = conn.execute("SELECT * FROM run WHERE id=?", (run_id,)).fetchone()
        print(f"  -> {r['status']}, check {'PASS' if r['check_passed'] else 'fail'}, "
              f"{r['steps']} steps, ${r['total_cost_usd']:.4f}  ({r['stop_reason']})")
    elif a.cmd == "ab":
        tasks = list_tasks(a.model) if a.tasks == "all" else a.tasks.split(",")
        arms = a.arms.split(",")
        batch_id = uuid.uuid4().hex[:8]
        quota_hit = False
        batch_cap = float(os.environ.get("AGENTMETER_BATCH_BUDGET_USD", "0") or 0)
        jobs = [(seed, t, arm) for seed in range(a.seeds) for t in tasks for arm in arms]
        for seed, t, arm in jobs:
            if True:
                spent = conn.execute("SELECT COALESCE(SUM(total_cost_usd),0) FROM run WHERE batch_id=?",
                                     (batch_id,)).fetchone()[0]
                if batch_cap and spent >= batch_cap:
                    print(f"\nSTOPPED: batch spend ${spent:.4f} reached the ${batch_cap} cap "
                          "(AGENTMETER_BATCH_BUDGET_USD).")
                    quota_hit = True
                    break
                print(f"  seed {seed} {t} [{arm}] ...", flush=True)
                run_id = _runner(a.agent)(conn, t, arm, a.model, batch_id=batch_id, seed=seed)
                r = conn.execute("SELECT status, stop_reason FROM run WHERE id=?", (run_id,)).fetchone()
                if r["status"] == "error" and "RateLimit" in (r["stop_reason"] or ""):
                    quota_hit = True
                    break
            if quota_hit:
                break
        print_report(conn, batch_id)
        if quota_hit:
            print("\nSTOPPED: the API quota ran out, so this batch is incomplete and NOT a fair A/B. "
                  "Runs marked 'error' were cut off by the quota, not by the agent.")
    elif a.cmd == "report":
        print_report(conn, a.batch)
    elif a.cmd == "forecast":
        import json as _json
        from . import forecast as F
        if a.prompt:
            print(_json.dumps(F.forecast(a.prompt, F.past_runs(conn, a.model)), indent=1))
        else:
            print(_json.dumps(F.evaluate(conn, a.model), indent=1))
    elif a.cmd == "rescore":
        from .config import WORKSPACES_DIR
        from .workspace import Workspace
        q = "SELECT id, task_id, check_passed FROM run WHERE status != 'running'"
        rows = conn.execute(q + (" AND task_id=?" if a.task else ""), (a.task,) if a.task else ()).fetchall()
        changed = 0
        for r in rows:
            ws = Workspace.__new__(Workspace)
            ws.task_dir, ws.path = TASKS_DIR / r["task_id"], WORKSPACES_DIR / r["id"]
            if not ws.path.exists():
                continue
            ws.env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
            ok, note = ws.run_check()
            if int(ok) != r["check_passed"]:
                changed += 1
            conn.execute("UPDATE run SET check_passed=?, check_note=? WHERE id=?", (int(ok), note, r["id"]))
            conn.execute("UPDATE forecast SET actual_failed=? WHERE run_id=?", (int(not ok), r["id"]))
        conn.commit()
        print(f"rescored {len(rows)} runs, {changed} changed")
    elif a.cmd == "results":
        from .report import write_results
        print("wrote", write_results(conn, a.batch))
    return 0


if __name__ == "__main__":
    sys.exit(main())
