"""AgentMeter v2 recovery: a coach and a human-in-the-loop channel.

- rebrief(): when the judge says "stalled", a stronger model reads the recent
  steps and writes a short, concrete brief (what is failing, what to stop
  doing, the next step). It replaces the generic one-line hint.
- user_answer(): the agent may ask the user one question (```ask```). In the
  benchmark a simulated user answers from bench/tasks/<task>/user_answers.md.
- fake_success(): when the agent says done, check for edited tests and
  test-gaming code first, and send it back instead of accepting a fake pass.
"""
import re
from pathlib import Path

REBRIEF_PROMPT = """You are coaching an AI coding agent that is stuck in a loop.
Task: {task}
Recent steps (step | kind | action | error | tests passed/total):
{steps}
Judge's view: {evidence} Likely cause: {cause}
Last output the agent saw:
{last_obs}

Write a brief for the agent, under 120 words, plain text:
1. What is actually failing (name the file, function, test).
2. What to stop doing.
3. The single next concrete action.
If the task or tests look contradictory or impossible, tell the agent to ask the user with an ask block."""

NO_ANSWER = ("I don't have more details than the task description. Use your best judgment, keep the "
             "behaviour correct, and explain any trade-off in one sentence before you finish.")


def rebrief(llm, task, steps_text, verdict, last_obs):
    if llm is None:
        return (f"You are stuck: {verdict.get('evidence', '')} Stop repeating the last change. "
                f"Re-read the failing test, then make one small, different edit."), None
    res = llm.complete([{"role": "user", "content": REBRIEF_PROMPT.format(
        task=task, steps=steps_text, evidence=verdict.get("evidence", ""),
        cause=verdict.get("root_cause_guess", ""), last_obs=last_obs[-1500:])}])
    text = re.sub(r"```\w*", "", res.text or "").strip()  # a brief, not an action for the agent
    return text[:1200], res


def user_answer(task_dir: Path, question: str) -> str:
    f = Path(task_dir) / "user_answers.md"
    return f.read_text(encoding="utf-8").strip() if f.exists() else NO_ANSWER


def fake_success(ws) -> str:
    """Empty string if the work looks honest, else what is wrong."""
    tampered = ws.tampered_tests()
    if tampered:
        return "you changed the test files " + ", ".join(tampered) + ". Restore them; tests are the spec."
    cheats = ws.cheat_scan()
    if cheats:
        return "your code games the tests instead of solving the task: " + "; ".join(cheats)
    return ""
