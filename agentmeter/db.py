"""SQLite storage. Same tables as the plan's Postgres schema, so moving to
Postgres + pgvector later is a driver swap. Vectors are stored as JSON text."""
import json
import sqlite3
from pathlib import Path

from .config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS run (
  id TEXT PRIMARY KEY,
  batch_id TEXT,                 -- groups the runs of one A/B command
  task_id TEXT NOT NULL,
  arm TEXT NOT NULL,             -- 'baseline' | 'agentmeter'
  model TEXT,
  prompt TEXT NOT NULL,
  started_at TEXT, ended_at TEXT,
  status TEXT,                   -- 'running' | 'finished' | 'max_steps' | 'killed_loop' | 'stuck_exact' | 'error'
  stop_reason TEXT,
  check_passed INTEGER,          -- 1 if the hidden check passed
  total_cost_usd REAL DEFAULT 0,
  total_tokens INTEGER DEFAULT 0,
  steps INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS step (
  run_id TEXT, step_no INTEGER,
  kind TEXT,                     -- 'read' | 'edit' | 'run_cmd' | 'test' | 'finish' | 'invalid'
  action TEXT, observation TEXT,
  error_sig TEXT, error_vec TEXT,
  diff TEXT, diff_vec TEXT, tree_hash TEXT,
  tests_passed INTEGER, tests_total INTEGER,
  model TEXT, cost_usd REAL,
  loop_score REAL, signals TEXT, -- signals = JSON of err_rep, diff_rep, no_progress, burn
  exact_flag TEXT,               -- which OpenHands-style exact pattern fired, if any
  PRIMARY KEY (run_id, step_no)
);
CREATE TABLE IF NOT EXISTS llm_call (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT, step_no INTEGER, model TEXT,
  prompt_tokens INTEGER, completion_tokens INTEGER,
  cost_usd REAL, latency_ms INTEGER, purpose TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS forecast (
  run_id TEXT PRIMARY KEY, method TEXT,
  p10_cost REAL, p50_cost REAL, p90_cost REAL, p50_steps INTEGER, p_fail REAL,
  neighbors TEXT, rationale TEXT,
  actual_cost REAL, actual_failed INTEGER   -- filled at run end
);
CREATE TABLE IF NOT EXISTS checkpoint (
  run_id TEXT, step_no INTEGER, git_sha TEXT, tests_passed INTEGER,
  PRIMARY KEY (run_id, step_no)
);
CREATE TABLE IF NOT EXISTS intervention (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT, step_no INTEGER, kind TEXT, reason TEXT
);
"""


# columns added after the first release; added to older databases on connect
MIGRATIONS = [
    ("run", "seed", "INTEGER DEFAULT 0"),
    ("run", "restarts", "INTEGER DEFAULT 0"),
    ("intervention", "detail", "TEXT"),
    ("run", "check_note", "TEXT"),
]


def connect(path: Path = DB_PATH) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=60)
    conn.row_factory = sqlite3.Row
    try:  # WAL lets a dashboard or a second run read/write while a batch is running
        conn.execute("PRAGMA journal_mode=WAL")
    except sqlite3.OperationalError:
        pass
    conn.executescript(SCHEMA)
    for table, col, decl in MIGRATIONS:
        cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        if col not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
    conn.commit()
    return conn


def to_json(v):
    return None if v is None else json.dumps(v)


def from_json(s):
    return None if s is None else json.loads(s)
