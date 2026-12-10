"""The four loop signals from the build plan, computed over the last W steps.

err_rep     share of earlier errors in the window that mean the same thing as the
            latest error (cosine >= 0.90). Catches the same failure in new words.
diff_rep    how similar the latest code change is to an earlier one in the window,
            or 1.0 if the workspace went back to an earlier state (undo/redo).
no_progress 1 if the number of passing tests has not gone up in the window.
burn        money spent since the last progress step, divided by a reference
            cost (the forecast p50 once the forecaster exists).

Errors and diffs usually land on different steps (edit, then test), so each
signal looks at the latest error / latest diff in the window, not only the
current step.
"""
from dataclasses import dataclass, field

from ..embed import cosine


@dataclass
class StepView:
    step_no: int
    error_vec: list = field(default=None)
    diff_vec: list = field(default=None)
    tree_hash: str = ""
    tests_passed: int = 0
    tests_total: int = 0
    cost_usd: float = 0.0


def compute_signals(history: list[StepView], cfg: dict) -> dict:
    win = history[-cfg["window"]:]
    cur = history[-1]

    # err_rep
    errs = [s for s in win if s.error_vec]
    err_rep = 0.0
    if len(errs) >= 2:
        latest, others = errs[-1], errs[:-1]
        err_rep = sum(cosine(latest.error_vec, o.error_vec) >= cfg["err_sim"] for o in others) / len(others)

    # diff_rep
    diffs = [s for s in win if s.diff_vec]
    diff_rep = 0.0
    if len(diffs) >= 2:
        latest = diffs[-1]
        diff_rep = max(cosine(latest.diff_vec, o.diff_vec) for o in diffs[:-1])
    revert = False
    if len(win) >= 3 and cur.tree_hash and cur.tree_hash != win[-2].tree_hash:
        revert = cur.tree_hash in {s.tree_hash for s in win[:-2]}
    if revert:
        diff_rep = 1.0
    diff_rep = max(0.0, min(1.0, diff_rep))

    # no_progress
    no_progress = 0.0
    all_green = cur.tests_total > 0 and cur.tests_passed == cur.tests_total
    if len(win) >= 4 and not all_green:
        first = win[0].tests_passed
        if max(s.tests_passed for s in win[1:]) <= first:
            no_progress = 1.0

    # burn: cost since the last step where passing tests reached a new best
    best, since = -1, 0.0
    for s in history:
        if s.tests_passed > best:
            best, since = s.tests_passed, 0.0
        else:
            since += s.cost_usd
    burn = since / cfg["burn_reference_usd"] if cfg["burn_reference_usd"] else 0.0

    return {
        "err_rep": round(err_rep, 3),
        "diff_rep": round(diff_rep, 3),
        "revert": revert,
        "no_progress": no_progress,
        "burn": round(burn, 3),
    }
