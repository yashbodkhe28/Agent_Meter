"""Baseline: a re-implementation of the exact-repeat patterns that the
OpenHands stuck detector documents (https://docs.openhands.dev/sdk/guides/agent-stuck-detector).
It compares text exactly, not meaning. It is what our semantic guard must beat.

Patterns covered (the two about monologues and context-window errors do not
apply to this simple agent):
- repeat_pair:  the same action AND observation 4 times in a row
- repeat_error: the same action 3 times in a row, each one erroring
- ping_pong:    two action/observation pairs alternating for 6 steps
"""


def exact_repeat_flag(pairs: list[tuple[str, str, bool]]) -> str | None:
    """pairs = [(action, observation, had_error), ...] oldest first."""
    if len(pairs) >= 4 and len({(a, o) for a, o, _ in pairs[-4:]}) == 1:
        return "repeat_pair"
    if len(pairs) >= 3:
        last3 = pairs[-3:]
        if len({a for a, _, _ in last3}) == 1 and all(e for _, _, e in last3):
            return "repeat_error"
    if len(pairs) >= 6:
        p = [(a, o) for a, o, _ in pairs[-6:]]
        if p[0] != p[1] and p[0] == p[2] == p[4] and p[1] == p[3] == p[5]:
            return "ping_pong"
    return None
