"""Runs ONE task with the OpenHands SDK agent, inside the Docker image
(docker/openhands/Dockerfile), and streams AgentMeter step records as JSON lines.

The host side (agentmeter/adapters/openhands.py) starts this in a container,
then writes the records into the AgentMeter database.

What the harness sees and does here:
- a Conversation callback turns every OpenHands action + observation into a step
  (cost and tokens come from OpenHands' own LiteLLM metrics, as deltas per step)
- after each step: git diff + tree hash, harness test run, normalized error,
  the AgentMeter loop score (same code as the native agent)
- baseline arm: OpenHands as shipped, with its built-in stuck detector ON
- agentmeter arm: the same, plus the semantic guard + LLM judge:
  "stalled" -> pause the agent and inject the judge's hint as a user message;
  "stalled" again or "regressing" -> stop the run
"""
import argparse
import json
import os
import subprocess
import sys

os.environ.setdefault("OPENHANDS_SUPPRESS_BANNER", "1")

from openhands.sdk import LLM, Conversation  # noqa: E402
from openhands.sdk.event import ActionEvent, AgentErrorEvent, ObservationEvent  # noqa: E402
from openhands.tools import get_default_agent  # noqa: E402

from agentmeter.config import GUARD  # noqa: E402
from agentmeter.embed import get_embedder  # noqa: E402
from agentmeter.guard import StepView, compute_signals, exact_repeat_flag, loop_score  # noqa: E402
from agentmeter.guard.judge import judge  # noqa: E402
from agentmeter.llm import LiteLLMClient  # noqa: E402
from agentmeter.meter import extract_error, parse_unittest  # noqa: E402

GIT = ["git", "-c", "safe.directory=*", "-c", "user.email=agentmeter@local", "-c", "user.name=agentmeter",
       "-c", "core.autocrlf=false"]
JUDGE_THRESHOLD = 0.55


def git(ws, *args):
    return subprocess.run([*GIT, *args], cwd=ws, capture_output=True, text=True, errors="replace").stdout


def diff_changed_lines(diff):
    keep = []
    for line in diff.splitlines():
        if line.startswith("+++ b/"):
            keep.append("file " + line[6:])
        elif line[:1] in "+-" and not line.startswith(("+++", "---")):
            keep.append(line)
    return "\n".join(keep)[:2000]


def run_tests(ws):
    try:
        r = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", ".", "-p", "test_*.py"],
                           cwd=ws, capture_output=True, text=True, errors="replace", timeout=60)
        return parse_unittest(r.stdout + r.stderr) or (0, 0)
    except subprocess.TimeoutExpired:
        return 0, 0


def describe(action_event):
    a = action_event.action
    tool = action_event.tool_name or ""
    if a is None:
        return tool, "invalid", tool
    cmd = getattr(a, "command", None)
    if tool == "terminal" or (cmd and not hasattr(a, "path")):
        text = str(cmd or "")
        kind = "test" if ("unittest" in text or "pytest" in text) else (
            "read" if text.strip().split(" ")[0] in ("cat", "ls", "head", "tail", "grep", "find") else "run_cmd")
        return tool, kind, text
    if hasattr(a, "path"):
        kind = "read" if cmd == "view" else "edit"
        return tool, kind, f"{cmd} {a.path}"
    if tool in ("finish", "FinishTool"):
        return tool, "finish", "finish"
    return tool, "run_cmd", tool


def obs_text(event):
    if isinstance(event, AgentErrorEvent):
        return f"AgentError: {event.error}"
    o = event.observation
    try:
        return o.text if isinstance(o.text, str) else str(o.text)
    except Exception:
        return str(o)[:4000]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--prompt-file", required=True)
    p.add_argument("--workspace", default="/workspace")
    p.add_argument("--out", required=True)
    p.add_argument("--model", default="gpt-5-mini")
    p.add_argument("--judge-model", default="gpt-5-nano")
    p.add_argument("--escalate-model", default="",
                   help="weak-model mode: switch the agent to this model when the judge says stalled")
    p.add_argument("--arm", default="baseline")
    p.add_argument("--max-steps", type=int, default=30)
    p.add_argument("--run-budget", type=float, default=0.10)
    a = p.parse_args()
    ws = a.workspace
    prompt = open(a.prompt_file, encoding="utf-8").read().strip()
    out = open(a.out, "w", encoding="utf-8")

    def emit(rec):
        out.write(json.dumps(rec) + "\n")
        out.flush()

    llm = LLM(model=a.model, api_key=os.environ.get("OPENAI_API_KEY"), usage_id="agent",
              drop_params=True, num_retries=4)
    agent = get_default_agent(llm=llm, cli_mode=True)
    judge_llm = LiteLLMClient(a.judge_model)
    emb = get_embedder()

    st = {"model": a.model, "escalated": False, "conv": None, "pending": {}, "step": 0, "cost": 0.0, "pt": 0, "ct": 0, "history": [],
          "rows": [], "pairs": [], "last_judge": -99, "stalls": 0, "hint": None, "stop": None,
          "spent_judge": 0.0}

    def metrics():
        m = st["conv"].conversation_stats.get_combined_metrics()
        u = m.accumulated_token_usage
        return m.accumulated_cost or 0.0, (u.prompt_tokens if u else 0), (u.completion_tokens if u else 0)

    def on_event(event):
        if isinstance(event, ActionEvent):
            st["pending"][event.id] = event
            if event.tool_name in ("finish", "FinishTool"):
                record(event, "Agent called finish.")
            return
        if not isinstance(event, (ObservationEvent, AgentErrorEvent)):
            return
        act = st["pending"].pop(getattr(event, "action_id", None), None)
        if act is None:
            return
        record(act, obs_text(event), is_error=isinstance(event, AgentErrorEvent) or
               bool(getattr(getattr(event, "observation", None), "is_error", False)))

    def record(act, observation, is_error=False):
        st["step"] += 1
        n = st["step"]
        tool, kind, action_text = describe(act)
        cost, pt, ct = metrics()
        d_cost, d_pt, d_ct = cost - st["cost"], pt - st["pt"], ct - st["ct"]
        st["cost"], st["pt"], st["ct"] = cost, pt, ct
        git(ws, "add", "-A")
        diff = git(ws, "diff", "--cached", "HEAD", "--unified=1")[:2000]
        tree = git(ws, "write-tree").strip()
        git(ws, "commit", "-q", "--allow-empty", "-m", f"step {n}")
        passed, total = run_tests(ws)
        observation = observation[:4000]
        err = extract_error(observation, 1 if is_error else None)
        evec = emb.embed(err) if err else None
        changed = diff_changed_lines(diff)
        dvec = emb.embed(changed) if changed else None
        st["pairs"].append((action_text, observation, bool(err)))
        exact = exact_repeat_flag(st["pairs"])
        st["history"].append(StepView(n, evec, dvec, tree, passed, total, d_cost))
        sig = compute_signals(st["history"], GUARD)
        score = loop_score(sig, GUARD)
        row = dict(step_no=n, kind=kind, action=action_text, error_sig=err, tests_passed=passed, tests_total=total)
        st["rows"].append(row)
        rec = dict(type="step", step_no=n, tool=tool, kind=kind, action=action_text[:2000],
                   thought=" ".join(getattr(t, "text", "") for t in (getattr(act, "thought", None) or []))[:500],
                   observation=observation, error_sig=err, error_vec=evec, diff=diff, diff_vec=dvec,
                   tree_hash=tree, tests_passed=passed, tests_total=total, cost_usd=d_cost,
                   prompt_tokens=d_pt, completion_tokens=d_ct, loop_score=score, signals=sig, exact_flag=exact,
                   model=st["model"])

        if a.arm == "agentmeter" and kind != "finish" and (score >= JUDGE_THRESHOLD or exact) \
                and n - st["last_judge"] >= 2 and not st["stop"]:
            st["last_judge"] = n
            verdict, jres = judge(judge_llm, prompt, st["rows"][-6:], sig)
            if jres:
                st["spent_judge"] += jres.cost_usd
                rec["judge_call"] = dict(model=jres.model, prompt_tokens=jres.prompt_tokens,
                                         completion_tokens=jres.completion_tokens, cost_usd=jres.cost_usd,
                                         latency_ms=jres.latency_ms)
            v = verdict["verdict"]
            if exact and v == "progress":  # the same failing action 3+ times is never progress
                v = verdict["verdict"] = "stalled"
            rec["signals"] = {**sig, "judge": v}
            if v == "stalled":
                st["stalls"] += 1
            if v == "regressing" or (v == "stalled" and st["stalls"] >= 2):
                st["stop"] = f"judge said {v}: {verdict.get('root_cause_guess', '')}"[:300]
                rec["intervention"] = dict(kind="loop_stop", reason=st["stop"], detail=json.dumps(verdict))
                st["conv"].pause()
            elif v == "stalled":
                if a.escalate_model and not st["escalated"]:
                    # model routing: the weak model is stuck, hand the rest of the run to the stronger one
                    st["conv"].switch_llm(LLM(model=a.escalate_model, api_key=os.environ.get("OPENAI_API_KEY"),
                                              usage_id="escalate", drop_params=True, num_retries=4))
                    st["escalated"], st["model"] = True, a.escalate_model
                hint = verdict.get("suggested_change") or "Try a different approach."
                st["hint"] = (f"[Harness note] You appear stuck: {verdict.get('evidence', '')} "
                              f"Suggested change: {hint} If the requirements or tests contradict each other, "
                              "say so and finish instead of rewriting again.")
                rec["intervention"] = dict(kind="hint", reason=hint, detail=json.dumps(verdict))
                st["conv"].pause()

        if a.run_budget and (st["cost"] + st["spent_judge"]) >= a.run_budget and not st["stop"]:
            st["stop"] = f"hit the ${a.run_budget} per-run spend cap"
            rec["intervention"] = dict(kind="budget_stop", reason=st["stop"])
            st["conv"].pause()
        emit(rec)

    conv = Conversation(agent=agent, workspace=ws, callbacks=[on_event], max_iteration_per_run=a.max_steps,
                        stuck_detection=True, visualizer=None)
    st["conv"] = conv
    conv.send_message(prompt + "\n\nWork in the current directory. Run the tests with `python -m unittest`.")
    error = None
    try:
        while True:
            conv.run()
            if st["hint"] and not st["stop"]:
                hint, st["hint"] = st["hint"], None
                conv.send_message(hint)
                continue
            break
    except Exception as e:  # LLM/API errors end the run, not the batch
        error = f"{type(e).__name__}: {e}"[:300]
    status = str(getattr(conv.state.execution_status, "value", conv.state.execution_status))
    if error:
        status_out, reason = "error", error
    elif st["stop"] and "spend cap" in st["stop"]:
        status_out, reason = "budget_stop", st["stop"]
    elif st["stop"]:
        status_out, reason = "killed_loop", st["stop"]
    elif status == "stuck":
        status_out, reason = "stuck_exact", "OpenHands built-in stuck detector"
    elif status == "finished":
        status_out, reason = "finished", "agent called finish"
    else:
        status_out, reason = "max_steps", f"OpenHands stopped with status {status} (step cap {a.max_steps})"
    emit(dict(type="end", status=status_out, stop_reason=reason, openhands_status=status))
    out.close()
    conv.close()


if __name__ == "__main__":
    main()
