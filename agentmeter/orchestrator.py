"""The control loop: run one task in one arm, meter every step, and (in the
agentmeter arm) forecast, route, judge, hint, roll back and retry.

Arms (same tasks, same step cap, same per-run spend cap):
- baseline:   one strong model + the OpenHands-style exact-repeat detector
              (on by default in OpenHands, so the baseline gets it too).
- agentmeter: everything on:
    forecast  -> p50/p90 cost before the run; budget stop at 1.5 x p90
    router    -> cheap model for routine steps, strong model when it matters
    guard     -> loop_score every step; >= 0.55 calls the progress judge
    judge     -> "stalled" once: inject its suggested change as a hint
                 "stalled" twice or "regressing": recovery
    recovery  -> roll back to the best checkpoint, write a handoff note,
                 restart with the next strategy (max 2 restarts)

The loop score and forecast are computed in BOTH arms (the baseline only
watches), so the dashboard can show when AgentMeter would have acted.

Ablation arms: am-no-router, am-no-judge, am-no-recovery (see ARMS_OFF).
Or AGENTMETER_DISABLE=router,judge,recovery,forecast (comma list).
With the judge disabled, the guard falls back to v0: stop when
loop_score > 0.7 for 2 steps in a row.
"""
import json
import os
from pathlib import Path

from . import agent
from . import forecast as fc_mod
from . import recovery
from .config import GUARD, MAX_STEPS, TASKS_DIR
from .embed import get_embedder
from . import coach
from .guard.judge import step_table as judge_step_table
from .guard import StepView, compute_signals, exact_repeat_flag, loop_score
from .guard.judge import judge
from .llm import LiteLLMClient, MockLLM, ModelView
from .meter import Meter, extract_error
from .router import Router
from .workspace import Workspace

JUDGE_THRESHOLD = 0.55
JUDGE_COOLDOWN = 2          # steps between judge calls
CHEAP_FOR = {"gpt-5-mini": "gpt-5-nano", "mock-strong": "mock-cheap",
             "anthropic/claude-sonnet-5-5": "anthropic/claude-haiku-5-5"}


def diff_changed_lines(diff: str) -> str:
    """File names plus added/removed lines; drops git headers and context."""
    keep = []
    for line in diff.splitlines():
        if line.startswith("+++ b/"):
            keep.append("file " + line[6:])
        elif line[:1] in "+-" and not line.startswith(("+++", "---")):
            keep.append(line)
    return "\n".join(keep)[:2000]


def make_models(task_dir: Path, model: str):
    """Returns (strong, cheap, judge_llm, escalate). judge_llm=None means heuristic judge (mock).

    Weak-model mode: set AGENTMETER_ESCALATE_MODEL (e.g. gpt-5-mini). Then the
    agent model is used for every step, and only a stalled/restarted run is
    switched up to the escalation model."""
    if model.startswith("mock"):
        strong_name = "mock-strong" if model == "mock" else model
        base = MockLLM(task_dir / "mock_replies.txt", model=strong_name)
        return base, ModelView(base, CHEAP_FOR.get(strong_name, strong_name)), None, None
    esc_name = os.environ.get("AGENTMETER_ESCALATE_MODEL")
    cheap_name = os.environ.get("AGENTMETER_CHEAP_MODEL") or (model if esc_name else CHEAP_FOR.get(model, model))
    judge_name = os.environ.get("AGENTMETER_JUDGE_MODEL") or (
        "gpt-5-nano" if model.startswith("gpt") else cheap_name)
    return (LiteLLMClient(model), LiteLLMClient(cheap_name), LiteLLMClient(judge_name),
            LiteLLMClient(esc_name) if esc_name else None)


ALL_PARTS = {"router", "judge", "recovery", "forecast", "coach", "ask"}
V2 = {"coach", "ask"}  # AgentMeter v2 parts, on only in the am-coach arm
# arm name -> parts switched OFF. Ablation arms switch off one part each.
ARMS_OFF = {
    "baseline": ALL_PARTS,
    "agentmeter": set(V2),
    "am-coach": set(),          # v2: coach rebrief + ask-user + fake-success check
    "am-no-router": {"router"} | V2,
    "am-no-judge": {"judge", "recovery"} | V2,   # guard v0: hard stop at loop_score > 0.7 x 2
    "am-no-recovery": {"recovery"},
}


def disabled(arm: str) -> set:
    env = {x.strip() for x in os.environ.get("AGENTMETER_DISABLE", "").split(",") if x.strip()}
    return set(ARMS_OFF[arm]) | (env if arm != "baseline" else set())


def run_task(conn, task_id: str, arm: str, model: str = "mock", batch_id=None,
             max_steps: int = MAX_STEPS, on_step=None, seed: int = 0) -> str:
    task_dir = TASKS_DIR / task_id
    prompt = (task_dir / "prompt.md").read_text(encoding="utf-8").strip()
    meter = Meter(conn)
    strong, cheap, judge_llm, escalate = make_models(task_dir, model)
    off = disabled(arm)
    acting = arm != "baseline"

    # forecast from past finished runs of the same model (computed in both arms)
    past = fc_mod.past_runs(conn, strong.model)
    fc = fc_mod.forecast(prompt, past)
    run_id = meter.start_run(task_id, arm, strong.model, prompt, batch_id)
    conn.execute("UPDATE run SET seed=? WHERE id=?", (seed, run_id))
    fc_mod.save_forecast(conn, run_id, fc)

    ws = Workspace(task_dir, run_id)
    emb = get_embedder()
    router = Router(cheap, strong, escalate) if "router" not in off else None
    guard_cfg = dict(GUARD)
    if fc["p50_cost"]:
        guard_cfg["burn_reference_usd"] = max(fc["p50_cost"], 1e-4)
    forecast_cap = (1.5 * fc["p90_cost"]) if (fc["method"] == "knn" and "forecast" not in off) else None
    run_budget = float(os.environ.get("AGENTMETER_RUN_BUDGET_USD", "0") or 0)

    def fresh_messages(extra=None):
        sys_prompt = agent.SYSTEM_PROMPT + (agent.ASK_ADDON if "ask" not in off else "")
        msgs = [{"role": "system", "content": sys_prompt},
                {"role": "user", "content": f"Task:\n{prompt}\n\nFiles in the repo:\n{ws.list_files()}"}]
        if extra:
            msgs.append({"role": "user", "content": extra})
        return msgs

    messages = fresh_messages()
    history: list[StepView] = []
    step_rows: list[dict] = []
    pairs: list[tuple[str, str, bool]] = []
    high_streak = 0
    stalls = 0
    restarts = 0
    last_judge_step = -99
    rejections = 0
    coach_llm = escalate or (strong if not model.startswith("mock") else None)
    best_passed, best_sha = -1, ws.head_sha()
    last_test_failed = False
    spent = 0.0
    status, reason = "max_steps", f"hit the {max_steps}-step cap"

    for step_no in range(1, max_steps + 1):
        llm, tier = router.pick(step_no, last_test_failed) if router else (strong, "strong")
        try:
            res = llm.complete(messages, metadata={"tags": [f"run_id:{run_id}", f"step_no:{step_no}"]})
        except Exception as e:  # API errors end the run instead of crashing the batch
            status, reason = "error", f"{type(e).__name__}: {e}"[:300]
            break
        meter.log_llm_call(run_id, step_no, res)
        spent += res.cost_usd

        kind, arg, body = agent.parse_action(res.text)
        step_kind = agent.classify(kind, arg, body)
        exit_code = None
        if kind == "done" and acting and "ask" not in off and rejections < 2:
            problem = coach.fake_success(ws)
            if problem:  # don't accept a fake pass: send it back once or twice
                rejections += 1
                meter.log_intervention(run_id, step_no, "reject_done", problem)
                kind, step_kind = "rejected", "invalid"
                observation = (f"[Harness] Not accepted: {problem} Solve it honestly, or if that is "
                               "impossible, ask the user with an ask block.")
        if kind == "ask":
            answer = coach.user_answer(task_dir, body)
            meter.log_intervention(run_id, step_no, "ask_user", body.strip()[:300], answer[:1000])
            observation = f"User answered: {answer}"
        elif kind == "rejected":
            pass
        elif kind == "done":
            observation = "Agent declared the task done."
        elif kind == "write":
            observation = ws.write_file(arg, body)
        elif kind == "bash":
            exit_code, out = ws.run(body)
            observation = f"exit code: {exit_code}\n{out}"
        else:
            observation = ("No valid action block found. Reply with exactly one ```bash``` or ```write``` "
                           "block, or ```done``` if the task is complete.")

        diff, tree = ws.snapshot()
        passed, total = ws.run_tests()
        error_sig = extract_error(observation, exit_code)
        if kind == "rejected":
            error_sig = "rejected done: " + observation[:150]
        if kind is None:  # a malformed reply is an error too, so repeated format failures count as a loop
            error_sig = "invalid action: reply had no valid action block"
        error_vec = emb.embed(error_sig) if error_sig else None
        changed = diff_changed_lines(diff)
        diff_vec = emb.embed(changed) if changed else None
        if step_kind == "test":
            last_test_failed = bool(error_sig)

        # checkpoint: tests did not get worse than the best so far
        progressed = passed > best_passed
        if passed >= best_passed:
            best_passed, best_sha = passed, ws.head_sha()
            conn.execute("INSERT OR REPLACE INTO checkpoint VALUES (?,?,?,?)", (run_id, step_no, best_sha, passed))

        action_text = agent.format_action(kind, arg, body)
        if kind is None:  # keep the raw reply so we can see what the model said
            action_text = "invalid: " + res.text[:500]
        pairs.append((action_text, observation, bool(error_sig)))
        exact = exact_repeat_flag(pairs)

        history.append(StepView(step_no, error_vec, diff_vec, tree, passed, total, res.cost_usd))
        sig = compute_signals(history, guard_cfg)
        score = loop_score(sig, guard_cfg)
        high_streak = high_streak + 1 if score > guard_cfg["stop_score"] else 0
        sig["tier"] = tier

        row = dict(step_no=step_no, kind=step_kind, action=action_text, error_sig=error_sig,
                   tests_passed=passed, tests_total=total)
        step_rows.append(row)
        meter.log_step(run_id, step_no, kind=step_kind, action=action_text[:2000],
                       observation=observation, error_sig=error_sig, error_vec=error_vec,
                       diff=diff, diff_vec=diff_vec, tree_hash=tree, tests_passed=passed,
                       tests_total=total, model=res.model, cost_usd=res.cost_usd,
                       loop_score=score, signals=sig, exact_flag=exact)
        if on_step:
            on_step(step_no, step_kind, score, passed, total, res.cost_usd)

        # ---- stop conditions shared by both arms ----
        if kind == "done":
            status, reason = "finished", "agent declared done"
            break
        # With the judge on, an exact repeat is not a kill: it sends the run to the
        # judge (stalled -> hint + escalate, twice -> rollback/restart), so the spend so far is not wasted.
        judge_on = acting and "judge" not in off
        if exact and not judge_on:
            meter.log_intervention(run_id, step_no, "exact_stop", f"exact-repeat pattern: {exact}")
            status, reason = "stuck_exact", f"exact-repeat detector: {exact}"
            break
        if run_budget and spent >= run_budget:
            meter.log_intervention(run_id, step_no, "budget_stop", f"spent ${spent:.4f} >= run cap ${run_budget}")
            status, reason = "budget_stop", f"hit the ${run_budget} per-run spend cap"
            break

        # ---- AgentMeter interventions ----
        judged_stalled = False
        if acting:
            if forecast_cap and spent > forecast_cap:
                meter.log_intervention(run_id, step_no, "budget_stop",
                                       f"spent ${spent:.4f} > 1.5 x forecast p90 (${fc['p90_cost']})")
                status, reason = "budget_stop", "spend passed 1.5 x forecast p90"
                break

            if "judge" in off:
                if high_streak >= guard_cfg["stop_consecutive"]:
                    why = (f"loop_score {score} > {guard_cfg['stop_score']} for {high_streak} steps "
                           f"(err_rep={sig['err_rep']}, diff_rep={sig['diff_rep']}, "
                           f"no_progress={sig['no_progress']}, burn={sig['burn']})")
                    meter.log_intervention(run_id, step_no, "loop_stop", why)
                    status, reason = "killed_loop", why
                    break
            elif (score >= JUDGE_THRESHOLD or exact) and step_no - last_judge_step >= JUDGE_COOLDOWN:
                last_judge_step = step_no
                verdict, jres = judge(judge_llm, prompt, step_rows[-6:], sig)
                if jres:
                    meter.log_llm_call(run_id, step_no, jres, purpose="judge")
                    spent += jres.cost_usd
                v = verdict["verdict"]
                if exact and v == "progress":  # the same failing action 3+ times is never progress
                    v = verdict["verdict"] = "stalled"
                    verdict.setdefault("evidence", f"exact-repeat pattern: {exact}")
                conn.execute("UPDATE step SET signals=? WHERE run_id=? AND step_no=?",
                             (json.dumps({**sig, "judge": v}), run_id, step_no))
                conn.commit()
                if v == "stalled":
                    stalls += 1
                    judged_stalled = True
                if v == "regressing" or (v == "stalled" and stalls >= 2):
                    if "recovery" in off or restarts >= recovery.MAX_RESTARTS:
                        meter.log_intervention(run_id, step_no, "loop_stop",
                                               f"judge: {v} ({verdict.get('evidence', '')})",
                                               json.dumps(verdict))
                        status, reason = "killed_loop", f"judge said {v} after {restarts} restarts: " \
                                                        f"{verdict.get('root_cause_guess', '')}"[:300]
                        break
                    # rollback + summary + restart with the next strategy
                    ws.reset_hard(best_sha)
                    steps_text = "\n".join(f"{r['step_no']} {r['kind']}: {(r['action'] or '')[:100]} -> "
                                           f"{(r['error_sig'] or 'ok')[:120]}" for r in step_rows[-10:])
                    note, sres = recovery.summarize(judge_llm, prompt, steps_text, error_sig or "none")
                    if sres:
                        meter.log_llm_call(run_id, step_no, sres, purpose="summary")
                        spent += sres.cost_usd
                    strategy = recovery.LADDER[restarts]
                    restarts += 1
                    if strategy == "strong_model" and router:
                        router.forced_strong = True
                    meter.log_intervention(run_id, step_no, "restart",
                                           f"rollback to checkpoint ({best_passed} tests passing), "
                                           f"restart #{restarts} strategy={strategy}", json.dumps(note))
                    messages = fresh_messages(recovery.handoff_message(note))
                    stalls, high_streak = 0, 0
                    history, pairs = [], []  # the new attempt gets a clean loop window
                    if router:
                        router.on_step(False, judged_stalled)
                    continue
                if v == "stalled" and "coach" not in off:
                    steps_text = judge_step_table(step_rows[-6:])
                    brief, bres = coach.rebrief(coach_llm, prompt, steps_text, verdict, observation)
                    if bres:
                        meter.log_llm_call(run_id, step_no, bres, purpose="coach")
                        spent += bres.cost_usd
                    meter.log_intervention(run_id, step_no, "rebrief", brief[:300], brief)
                    observation += f"\n\n[Harness coach] You appear stuck. {brief}"
                elif v == "stalled":
                    hint = verdict.get("suggested_change") or "Try a different approach."
                    meter.log_intervention(run_id, step_no, "hint", hint, json.dumps(verdict))
                    observation += (f"\n\n[Harness note] You appear stuck: {verdict.get('evidence', '')} "
                                    f"Suggested change: {hint}")
            if router:
                router.on_step(progressed, judged_stalled)

        messages.append({"role": "assistant", "content": res.text})
        messages.append({"role": "user", "content": f"Observation:\n{observation}"})

    conn.execute("UPDATE run SET restarts=? WHERE id=?", (restarts, run_id))
    meter.end_run(run_id, status, reason, *ws.run_check())
    fc_mod.close_forecast(conn, run_id)
    return run_id
