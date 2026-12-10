"""The meter: writes one row per LLM call and one row per agent step,
and turns raw command output into a normalized error signature."""
import re
import uuid
from datetime import datetime, timezone

from .db import to_json

# --- error extraction and normalization -------------------------------------

_ERROR_LINE = re.compile(
    r"^\s*(?:[\w.]*(?:Error|Exception|Exit)\b.*|FAIL: .*|ERROR: .*|.*command not found.*|.*No such file or directory.*)$"
)

_NORMALIZERS = [
    (re.compile(r'File "[^"]+", line \d+'), 'File "<path>", line <n>'),
    (re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I), "<uuid>"),
    (re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?"), "<ts>"),
    (re.compile(r"0x[0-9a-fA-F]+"), "<hex>"),
    (re.compile(r"(?:[A-Za-z]:)?(?:[\\/][\w.\-]+){2,}"), "<path>"),
    (re.compile(r"\bline \d+"), "line <n>"),
    (re.compile(r"\b\d+\.\d+s\b"), "<dur>"),
]


def normalize_error(text: str) -> str:
    for pattern, repl in _NORMALIZERS:
        text = pattern.sub(repl, text)
    return re.sub(r"\s+", " ", text).strip()


def extract_error(observation: str, exit_code: int | None = None) -> str:
    """Keep only the lines that say what went wrong (exception type and message,
    failing test names), drop tracebacks and noise, then normalize."""
    lines, seen = [], set()
    for line in observation.splitlines():
        if _ERROR_LINE.match(line):
            norm = normalize_error(line)
            if norm not in seen:
                seen.add(norm)
                lines.append(norm)
    if not lines and exit_code not in (None, 0):
        lines.append(f"nonzero exit {exit_code}")
    return " | ".join(lines[:6])


def parse_unittest(output: str):
    """Return (passed, total) from `python -m unittest` output, or None."""
    m = re.search(r"Ran (\d+) tests?", output)
    if not m:
        return None
    total = int(m.group(1))
    bad = 0
    f = re.search(r"FAILED \(([^)]*)\)", output)
    if f:
        for part in f.group(1).split(","):
            k, _, v = part.strip().partition("=")
            if k in ("failures", "errors") and v.isdigit():
                bad += int(v)
    return total - bad, total


# --- database writes -----------------------------------------------------------

def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Meter:
    def __init__(self, conn):
        self.conn = conn

    def start_run(self, task_id, arm, model, prompt, batch_id=None) -> str:
        run_id = str(uuid.uuid4())
        self.conn.execute(
            "INSERT INTO run (id, batch_id, task_id, arm, model, prompt, started_at, status) "
            "VALUES (?,?,?,?,?,?,?, 'running')",
            (run_id, batch_id, task_id, arm, model, prompt, _now()),
        )
        self.conn.commit()
        return run_id

    def log_llm_call(self, run_id, step_no, res, purpose="agent"):
        self.conn.execute(
            "INSERT INTO llm_call (run_id, step_no, model, prompt_tokens, completion_tokens, "
            "cost_usd, latency_ms, purpose, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (run_id, step_no, res.model, res.prompt_tokens, res.completion_tokens,
             res.cost_usd, res.latency_ms, purpose, _now()),
        )
        self.conn.commit()

    def log_step(self, run_id, step_no, **f):
        self.conn.execute(
            "INSERT OR REPLACE INTO step (run_id, step_no, kind, action, observation, error_sig, "
            "error_vec, diff, diff_vec, tree_hash, tests_passed, tests_total, model, cost_usd, "
            "loop_score, signals, exact_flag) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (run_id, step_no, f.get("kind"), f.get("action"), f.get("observation"),
             f.get("error_sig"), to_json(f.get("error_vec")), f.get("diff"),
             to_json(f.get("diff_vec")), f.get("tree_hash"), f.get("tests_passed"),
             f.get("tests_total"), f.get("model"), f.get("cost_usd"), f.get("loop_score"),
             to_json(f.get("signals")), f.get("exact_flag")),
        )
        self.conn.commit()

    def log_intervention(self, run_id, step_no, kind, reason, detail=None):
        self.conn.execute(
            "INSERT INTO intervention (run_id, step_no, kind, reason, detail) VALUES (?,?,?,?,?)",
            (run_id, step_no, kind, reason, detail),
        )
        self.conn.commit()

    def end_run(self, run_id, status, stop_reason, check_passed, check_note=None):
        tot = self.conn.execute(
            "SELECT COALESCE(SUM(cost_usd),0) c, COALESCE(SUM(prompt_tokens+completion_tokens),0) t "
            "FROM llm_call WHERE run_id=?", (run_id,)).fetchone()
        steps = self.conn.execute("SELECT COUNT(*) FROM step WHERE run_id=?", (run_id,)).fetchone()[0]
        self.conn.execute(
            "UPDATE run SET status=?, stop_reason=?, check_passed=?, check_note=?, ended_at=?, "
            "total_cost_usd=?, total_tokens=?, steps=? WHERE id=?",
            (status, stop_reason, int(bool(check_passed)), check_note, _now(), tot["c"], tot["t"],
             steps, run_id),
        )
        self.conn.commit()
