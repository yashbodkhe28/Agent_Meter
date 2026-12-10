"""All paths, prices and thresholds in one place."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
DB_PATH = DATA_DIR / "agentmeter.db"
WORKSPACES_DIR = DATA_DIR / "workspaces"
TASKS_DIR = ROOT / "bench" / "tasks"

# USD per 1M tokens (input, output).
# Mock models are priced like real ones so simulated runs show realistic costs.
# For real models we ask LiteLLM for the price first and only fall back to this table.
PRICES = {
    "mock-strong": (3.00, 15.00),  # Sonnet-class pricing
    "mock-cheap": (0.25, 1.25),    # Haiku-class pricing
}

MAX_STEPS = 30          # hard step cap for every run (both arms)
OBS_LIMIT = 4000        # characters of command output we keep per step

# Loop guard v0 (starting values from the build plan; tune on tuning tasks, then freeze)
GUARD = {
    "window": 6,              # W: how many recent steps we look at
    "err_sim": 0.90,          # cosine similarity that counts as "same error"
    "w_err": 0.35,
    "w_diff": 0.25,
    "w_progress": 0.25,
    "w_burn": 0.15,
    "stop_score": 0.70,       # stop the run when loop_score > this ...
    "stop_consecutive": 2,    # ... for this many steps in a row
    "burn_reference_usd": 0.05,  # stands in for the forecast p50 until the forecaster exists
}
