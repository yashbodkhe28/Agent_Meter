"""Model routing, policy v1 (rules). Picks a cheap or strong model per step.

- First step (planning) and any step right after a failed test -> strong.
- Escalate to strong after the judge says "stalled".
- Otherwise (reading, listing, running tests, small edits) -> cheap.
- Drop back to cheap after 3 progress steps in a row.

Escalation (weak-model mode): when an `escalate` model is given, a "stalled"
verdict or a strong-model restart switches to that stronger model instead.
"""


class Router:
    def __init__(self, cheap, strong, escalate=None):
        self.cheap, self.strong, self.escalate = cheap, strong, escalate
        self.forced_strong = False
        self.progress_streak = 0

    def on_step(self, progressed: bool, judged_stalled: bool):
        if judged_stalled:
            self.forced_strong = True
            self.progress_streak = 0
        elif progressed:
            self.progress_streak += 1
            if self.progress_streak >= 3:
                self.forced_strong = False
        else:
            self.progress_streak = 0

    def pick(self, step_no: int, last_test_failed: bool):
        if self.forced_strong and self.escalate is not None:
            return self.escalate, "escalate"
        if self.forced_strong or step_no == 1 or last_test_failed:
            return self.strong, "strong"
        return self.cheap, "cheap"
