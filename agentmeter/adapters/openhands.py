"""Host side of the OpenHands SDK adapter.

Creates the same git workspace as the native agent, runs the OpenHands agent
in Docker (image agentmeter-openhands:1.68, see docker/openhands/Dockerfile)
with the workspace and this repo mounted, then writes the JSON-line step
records into the AgentMeter database, scores the forecast and runs the hidden
check + anti-cheat on the host. Arms: baseline (OpenHands as shipped, built-in
stuck detector on) and agentmeter (plus semantic guard, judge, hints, stop).
"""
import json
import os
import subprocess
from pathlib import Path

from .. import forecast as fc_mod
from ..config import MAX_STEPS, ROOT, TASKS_DIR
from ..llm import LLMResult
from ..meter import Meter
from ..workspace import Workspace

IMAGE = "agentmeter-openhands:1.68"
CHEAP_FOR = {"gpt-5-mini": "gpt-5-nano"}


def _docker_path(p: Path) -> str:
    return str(p.resolve())


def run_task_openhands(conn, task_id, arm, model="gpt-5-mini", batch_id=None, seed=0,
                       max_steps=MAX_STEPS, on_step=None) -> str:
    if arm not in ("baseline", "agentmeter"):
        raise ValueError("the OpenHands adapter supports the baseline and agentmeter arms")
    task_dir = TASKS_DIR / task_id
    prompt = (task_dir / "prompt.md").read_text(encoding="utf-8").strip()
    meter = Meter(conn)
    label = f"openhands/{model}"
    fc = fc_mod.forecast(prompt, fc_mod.past_runs(conn, label))
    run_id = meter.start_run(task_id, arm, label, prompt, batch_id)
    conn.execute("UPDATE run SET seed=? WHERE id=?", (seed, run_id))
    fc_mod.save_forecast(conn, run_id, fc)
    ws = Workspace(task_dir, run_id)

    out_dir = ws.path.parent / f"{run_id}.oh"
    out_dir.mkdir(exist_ok=True)
    (out_dir / "prompt.md").write_text(prompt, encoding="utf-8")
    budget = os.environ.get("AGENTMETER_RUN_BUDGET_USD", "0.10") or "0"
    cmd = ["docker", "run", "--rm",
           "-v", f"{_docker_path(ws.path)}:/workspace",
           "-v", f"{_docker_path(ROOT / 'agentmeter')}:/am/agentmeter:ro",
           "-v", f"{_docker_path(out_dir)}:/out",
           "-e", "OPENAI_API_KEY", "-e", "PYTHONPATH=/am", "-e", "OPENHANDS_SUPPRESS_BANNER=1",
           IMAGE, "python", "-m", "agentmeter.adapters.openhands_runner",
           "--prompt-file", "/out/prompt.md", "--out", "/out/steps.jsonl", "--workspace", "/workspace",
           "--model", model, "--judge-model", "gpt-5-nano" if model.startswith("gpt") else model, "--arm", arm,
           "--max-steps", str(max_steps), "--run-budget", budget,
           "--escalate-model", os.environ.get("AGENTMETER_ESCALATE_MODEL", "") if arm == "agentmeter" else ""]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=60 * 30)
        log = proc.stdout + proc.stderr
    except subprocess.TimeoutExpired:
        log = "docker run timed out after 30 minutes"
    (out_dir / "container.log").write_text(log, encoding="utf-8")

    status, reason = "error", "runner produced no end record (see container.log): " + log[-200:]
    steps_file = out_dir / "steps.jsonl"
    if steps_file.exists():
        for line in steps_file.read_text(encoding="utf-8").splitlines():
            rec = json.loads(line)
            if rec["type"] == "end":
                status, reason = rec["status"], rec["stop_reason"]
                continue
            n = rec["step_no"]
            step_label = f"openhands/{rec.get('model', model)}"
            meter.log_llm_call(run_id, n, LLMResult("", step_label, rec["prompt_tokens"], rec["completion_tokens"],
                                                     rec["cost_usd"], 0))
            if rec.get("judge_call"):
                j = rec["judge_call"]
                meter.log_llm_call(run_id, n, LLMResult("", j["model"], j["prompt_tokens"],
                                                         j["completion_tokens"], j["cost_usd"], j["latency_ms"]),
                                   purpose="judge")
            obs = rec["observation"]
            if rec.get("thought"):
                obs = f"[thought] {rec['thought']}\n\n{obs}"
            meter.log_step(run_id, n, kind=rec["kind"], action=rec["action"], observation=obs,
                           error_sig=rec["error_sig"], error_vec=rec["error_vec"], diff=rec["diff"],
                           diff_vec=rec["diff_vec"], tree_hash=rec["tree_hash"],
                           tests_passed=rec["tests_passed"], tests_total=rec["tests_total"], model=step_label,
                           cost_usd=rec["cost_usd"], loop_score=rec["loop_score"], signals=rec["signals"],
                           exact_flag=rec["exact_flag"])
            if rec.get("intervention"):
                iv = rec["intervention"]
                meter.log_intervention(run_id, n, iv["kind"], iv["reason"], iv.get("detail"))
            if on_step:
                on_step(n, rec["kind"], rec["loop_score"], rec["tests_passed"], rec["tests_total"], rec["cost_usd"])
    if status == "stuck_exact":
        meter.log_intervention(run_id, None, "exact_stop", "OpenHands built-in stuck detector fired")
    meter.end_run(run_id, status, reason, *ws.run_check())
    fc_mod.close_forecast(conn, run_id)
    return run_id
