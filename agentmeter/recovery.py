"""Self-healing recovery: checkpoint, roll back, summarize, restart.

- Checkpoint: after any step where tests passed >= the best so far, remember the git sha.
- Rollback:   git reset --hard <best sha>.
- Summarize:  an LLM writes a handoff note for a fresh attempt (heuristic in mock mode).
- Restart:    a fresh conversation with the task + the handoff note, next strategy
              from the ladder. At most 2 restarts, then stop and say why.
"""
import json
import re

SUMMARY_PROMPT = """An AI coding agent failed at this task. Write a handoff note for a fresh attempt.
Task: {task_prompt}
Steps taken (condensed):
{steps}
Final errors: {errors}

Return JSON:
{{"what_was_tried": ["..."], "why_it_failed": "...",
 "do_not_repeat": ["specific approaches or edits to avoid"],
 "recommended_plan": ["step 1", "step 2", "step 3"],
 "needs_stronger_model": true | false}}
Be specific: name files, functions and commands. Under 200 words."""

# strategy ladder, one entry per restart
LADDER = ["new_approach", "strong_model"]
MAX_RESTARTS = len(LADDER)


def summarize(llm, task_prompt, steps_text, errors):
    if llm is None:
        return {"what_was_tried": ["several rewrites of the same function"],
                "why_it_failed": f"the same error kept coming back: {errors[:200]}",
                "do_not_repeat": ["rewriting the function again without re-reading the failing test"],
                "recommended_plan": ["read the failing test", "check the requirements for conflicts",
                                     "make one minimal change or report the conflict"],
                "needs_stronger_model": False}, None
    res = llm.complete([{"role": "user", "content": SUMMARY_PROMPT.format(
        task_prompt=task_prompt, steps=steps_text, errors=errors)}])
    m = re.search(r"\{.*\}", res.text or "", re.S)
    try:
        note = json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        note = {}
    if not note:
        note = {"why_it_failed": (res.text or "")[:600]}
    return note, res


def handoff_message(note: dict) -> str:
    return ("A previous attempt at this task failed and the workspace was rolled back to its last good state.\n"
            "Handoff note from that attempt:\n" + json.dumps(note, indent=1) +
            "\nUse a different approach. If the requirements or tests contradict each other, "
            "do not keep rewriting: explain the conflict in one sentence and reply ```done```.")
