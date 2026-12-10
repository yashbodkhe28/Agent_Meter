"""Stage two of the loop guard: an LLM progress judge, called only when the
cheap loop_score is suspicious (>= 0.55), so it stays a small share of spend.

Verdicts: progress | stalled | regressing.
"""
import json
import re

JUDGE_PROMPT = """You are auditing an autonomous coding agent. Decide if it is making progress.
Task: {task_prompt}
Last {n} steps (step, kind, action, error summary, tests passed/total):
{step_table}

Answer in JSON only:
{{"verdict": "progress" | "stalled" | "regressing",
 "evidence": "<one sentence citing step numbers>",
 "root_cause_guess": "<one sentence>",
 "suggested_change": "<one concrete different approach>"}}
Rules: "stalled" means the same underlying problem for 3+ steps even if the wording or code differs.
"regressing" means tests passed went down or previously working files were broken.
If the requirements or tests contradict each other, say so in root_cause_guess."""


def step_table(steps: list[dict]) -> str:
    lines = []
    for s in steps:
        action = (s["action"] or "").splitlines()[0][:80] if s["action"] else ""
        lines.append(f"{s['step_no']} | {s['kind']} | {action} | {(s['error_sig'] or '-')[:160]} | "
                     f"{s['tests_passed']}/{s['tests_total']}")
    return "\n".join(lines)


def parse_verdict(text: str) -> dict:
    m = re.search(r"\{.*\}", text or "", re.S)
    try:
        v = json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        v = {}
    if v.get("verdict") not in ("progress", "stalled", "regressing"):
        v["verdict"] = "progress"  # unparseable -> do nothing (fail safe: never kill on a parse error)
    return v


def heuristic_verdict(sig: dict, steps: list[dict]) -> dict:
    """Stand-in judge for mock runs (no LLM)."""
    tp = [s["tests_passed"] or 0 for s in steps]
    if len(tp) >= 2 and tp[-1] < max(tp[:-1]):
        return {"verdict": "regressing", "evidence": "tests passed went down",
                "root_cause_guess": "a recent edit broke working code",
                "suggested_change": "roll back to the last good state and make a smaller change"}
    if sig["err_rep"] >= 0.5 and sig["no_progress"]:
        return {"verdict": "stalled", "evidence": f"same error repeated over steps {steps[0]['step_no']}-{steps[-1]['step_no']}",
                "root_cause_guess": "the same failing test keeps failing after each rewrite",
                "suggested_change": "re-read the failing test and the requirements; check whether they conflict before editing again"}
    return {"verdict": "progress", "evidence": "", "root_cause_guess": "", "suggested_change": ""}


def judge(llm, task_prompt: str, steps: list[dict], sig: dict):
    """Returns (verdict_dict, LLMResult or None)."""
    if llm is None:
        return heuristic_verdict(sig, steps), None
    prompt = JUDGE_PROMPT.format(task_prompt=task_prompt, n=len(steps), step_table=step_table(steps))
    res = llm.complete([{"role": "user", "content": prompt}])
    return parse_verdict(res.text), res
