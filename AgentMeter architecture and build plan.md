# AgentMeter: architecture and build plan

Dec 10, 2026 · @GJ

## Summary

AgentMeter is a harness that wraps an open-source AI coding agent and makes it cheaper, more predictable and less likely to loop. It forecasts what a task will cost before it starts, catches the agent when it is going in circles, rolls back and retries with a better plan, and proves all of this with a measured A/B benchmark.

The pitch in one line: **"Emergent users complain that credits disappear into agent loops and failed fixes. I built a harness that forecasts the cost before you start, kills loops early, and recovers on its own, and here is the benchmark showing how many credits it saves."**

The system has seven parts, built in this order of value:

1. **Meter**: per-step cost, tokens, latency and outcome for every LLM call, via a LiteLLM proxy and Langfuse traces.
2. **Loop guard**: semantic loop detection from embeddings of errors and diffs, confirmed by an LLM progress judge.
3. **Forecast**: a RAG estimate of cost and failure risk from similar past tasks, with its accuracy measured.
4. **Recovery**: rollback to the last good checkpoint, a failure summary, then a restart with a new strategy or cheaper model.
5. **Router**: picks a cheap or strong model per step from the step type and recent failures.
6. **Eval harness**: 30+ tasks run with and without AgentMeter, reporting credits saved, success rate and time.
7. **Dashboard**: live run view, forecast versus actual, loop alerts and the benchmark results.

**Legend used in this doc.** **\[V\]** = verified this session against the project's own site, repo or docs (linked in Sources). **\[I\]** = inferred or a design choice of mine, not checked against a source.

## Base agent: OpenHands SDK, with mini-swe-agent as the fallback

Build on the **OpenHands Software Agent SDK**. It is MIT licensed, runs headless from Python, takes a `base_url` so every call can go through our LiteLLM proxy, exposes an event `callbacks` hook, and runs agents in Docker workspaces. bolt.diy is the wrong base: it runs in a browser WebContainer, has no documented headless mode, and its maintainers say no new features are planned.

| Option | License | Headless runs | Fit for AgentMeter |
| --- | --- | --- | --- |
| [OpenHands SDK](https://github.com/OpenHands/software-agent-sdk) | MIT \[V\] | Yes: `Conversation(...).run()` from a script \[V\] | **Pick.** `LLM(base_url=...)` \[V\], `callbacks` on `Conversation` \[V\], Docker workspaces \[V\]. 94k stars on the main repo \[V\]. |
| [mini-swe-agent](https://github.com/SWE-agent/mini-swe-agent) | MIT \[V\] | Yes, plus batch mode for SWE-bench \[V\] | **Fallback for the build-today slice.** About 100 lines of loop, bash-only, calls models through litellm \[V\], so it is trivial to wrap if the OpenHands SDK fights you. |
| [bolt.diy](https://github.com/stackblitz-labs/bolt.diy) | MIT \[V\] | Not documented \[V\] | Reject. Browser WebContainer app, "no new features are planned" \[V\], and WebContainer has separate commercial terms for enterprise use \[V\]. |

**One important finding.** OpenHands already ships a stuck detector, on by default, that catches five exact-repeat patterns: the same action and observation 4+ times, the same failing action 3+ times, monologues, ping-pong and context-window errors ([docs](https://docs.openhands.dev/sdk/guides/agent-stuck-detector)) \[V\]. It compares field contents, not meaning \[V\]. This is a gift: it becomes the **baseline** your semantic loop guard must beat. Loops where the agent rewrites the same broken fix with different wording will slip past exact matching. Showing that you catch those earlier is your headline result \[I\].

**Keep the harness agent-agnostic.** All metering lives in the LiteLLM proxy and all control lives in a thin adapter, so swapping OpenHands for mini-swe-agent costs one file \[I\]. That also lets you say in the pitch that it would sit in front of Emergent's own agents.

## Architecture

The orchestrator is the brain; the LiteLLM gateway is the choke point that sees and prices every model call. Because metering and routing live in the gateway, any agent that accepts a `base_url` can be plugged in \[I\].

&#91;embedded content: AgentMeter architecture · 11 components\]

**One run, step by step:**

1. The forecaster embeds the task, pulls similar past runs from pgvector and sets a p50/p90 cost and failure risk; p90 × 1.5 becomes the budget cap.
2. The orchestrator starts the agent in a Docker workspace. The agent calls the model name `agentmeter-auto` through the gateway, which picks the cheap or strong tier, prices the call and logs it to Postgres and Langfuse.
3. After each step the meter records the action, the normalized error, the git diff and the test counts, with their embeddings, and the recovery manager commits a checkpoint if tests did not get worse.
4. The loop guard scores the step. Above the threshold it asks the LLM judge; the orchestrator then injects a hint, or rolls back and restarts with a failure summary and a new strategy.
5. At the end, actual cost and outcome are written back to the forecast row, so every run makes the next forecast better.

## Components and tech stack

Everything runs on one laptop with Docker Compose: Postgres with pgvector, LiteLLM proxy, Langfuse, the AgentMeter API, and the dashboard. Python for the backend, React for the dashboard, so the stack mirrors what Emergent's builder generates (FastAPI + React) \[I\].

| Component | What it does | Library or tool | Status |
| --- | --- | --- | --- |
| Agent runner | Runs one task in a Docker workspace, streams events | [OpenHands SDK](https://github.com/OpenHands/software-agent-sdk) `Conversation` + `callbacks` | \[V\] exists; pause/redirect API \[I\] |
| LLM gateway | Every model call goes here; prices it, tags it, logs it | [LiteLLM proxy](https://docs.litellm.ai/docs/proxy/cost_tracking): `x-litellm-response-cost` header, `metadata.tags`, spend logs, `max_budget` per key | \[V\] |
| Step meter | Custom proxy callback that writes one `llm_call` row per call with run\_id and step\_no from tags | LiteLLM `CustomLogger.async_log_success_event`, registered as `callbacks: custom_callbacks.proxy_handler_instance` ([docs](https://docs.litellm.ai/docs/proxy/logging)) | \[V\] |
| Tracing | Full prompt and response per step, nested by run | [Langfuse](https://github.com/langfuse/langfuse) self-hosted with `docker compose up`, fed by LiteLLM `success_callback: ["langfuse"]` | \[V\] MIT except `ee` folders |
| Embeddings | Vectors for errors, diffs and task prompts | [fastembed](https://github.com/qdrant/fastembed), `BAAI/bge-small-en-v1.5`, 384 dims, CPU via ONNX, no torch | \[V\] |
| Vector store and DB | Runs, steps, checkpoints, vectors, forecasts | Postgres + [pgvector](https://github.com/pgvector/pgvector) image `pgvector/pgvector:pg17`, cosine `<=>`, HNSW index | \[V\] |
| Loop guard | Scores each step for repetition and progress | Own code: embeddings + LLM judge (cheap model) | \[I\] design |
| Forecaster | Predicts cost, steps and failure risk before a run | Own code: k-NN over past runs in pgvector + quantile estimate | \[I\] design |
| Recovery manager | Rollback, summarize, restart | git in the workspace (`git stash`/`git reset --hard <sha>`), LLM summarizer | \[I\] design |
| Router | Picks the model per step | LiteLLM model groups (`cheap`, `strong`) + own policy | \[I\] design |
| API | Runs, live events, forecasts, eval results | FastAPI + server-sent events | \[I\] choice |
| Dashboard | Live run view, forecast vs actual, benchmark | React + Vite + Recharts; Streamlit for the build-today version | \[I\] choice |
| Eval harness | Runs 30+ tasks, A/B, writes results | Own runner + pytest checks per task; optional SWE-bench subset via mini-swe-agent batch mode | \[I\] design |

**Models \[I\].** Use two tiers behind the proxy so routing is real: a cheap model (for example Claude Haiku or GPT-4o-mini class) and a strong one (Claude Sonnet class). Check current model names and prices on the day you build. Budget roughly $20 to $60 of API credits for a full 30-task A/B run; measure the first 5 tasks before running all of them.

## Data schema

Six Postgres tables hold everything; Langfuse keeps the full prompt text, and Postgres keeps the numbers and vectors the algorithms need \[I\]. Each LLM call is tagged by the adapter with `run_id` and `step_no` so the proxy callback can join it to the step.

```sql
CREATE EXTENSION IF NOT EXISTS vector;

-- one row per task attempt (a task can have several runs: baseline, agentmeter, retries)
CREATE TABLE run (
  id            uuid PRIMARY KEY,
  task_id       text NOT NULL,              -- e.g. 'todo-auth-03'
  arm           text NOT NULL,              -- 'baseline' | 'agentmeter'
  parent_run_id uuid REFERENCES run(id),    -- set when recovery restarts
  strategy      text,                       -- 'default' | 'decompose' | 'cheap-model' ...
  prompt        text NOT NULL,
  prompt_vec    vector(384),
  started_at    timestamptz, ended_at timestamptz,
  status        text,                       -- 'running' | 'passed' | 'failed' | 'killed' | 'budget'
  total_cost_usd numeric(10,5) DEFAULT 0,
  total_tokens  int DEFAULT 0,
  steps         int DEFAULT 0,
  langfuse_trace_id text
);

-- one row per agent step (action + observation)
CREATE TABLE step (
  run_id      uuid REFERENCES run(id),
  step_no     int,
  kind        text,          -- 'plan' | 'edit' | 'run_cmd' | 'read' | 'test' | 'finish'
  action      text,          -- command or tool call, truncated
  observation text,          -- output, truncated to 4 KB
  error_sig   text,          -- normalized error (paths, line numbers, hex stripped)
  error_vec   vector(384),
  diff        text,          -- git diff of this step
  diff_vec    vector(384),
  tests_passed int, tests_total int,
  model       text,
  cost_usd    numeric(10,5),
  loop_score  real,          -- 0..1 from the loop guard
  judge_verdict text,        -- 'progress' | 'stalled' | 'regressing'
  PRIMARY KEY (run_id, step_no)
);

-- one row per LLM call, written by the LiteLLM custom callback
CREATE TABLE llm_call (
  id bigserial PRIMARY KEY, run_id uuid, step_no int,
  model text, prompt_tokens int, completion_tokens int,
  cost_usd numeric(10,6), latency_ms int, purpose text  -- 'agent' | 'judge' | 'summary'
);

-- git sha after every step where tests did not get worse
CREATE TABLE checkpoint (
  run_id uuid, step_no int, git_sha text, tests_passed int,
  PRIMARY KEY (run_id, step_no)
);

-- forecast made before the run, scored after
CREATE TABLE forecast (
  run_id uuid PRIMARY KEY REFERENCES run(id),
  p50_cost numeric, p90_cost numeric, p50_steps int,
  p_fail real, neighbors uuid[], rationale text,
  actual_cost numeric, actual_failed boolean   -- filled at run end
);

-- every intervention the harness makes
CREATE TABLE intervention (
  id bigserial PRIMARY KEY, run_id uuid, step_no int,
  kind text,        -- 'warn' | 'rollback' | 'restart' | 'route_down' | 'route_up' | 'budget_stop'
  reason text, summary text, new_run_id uuid
);

CREATE INDEX ON run  USING hnsw (prompt_vec vector_cosine_ops);
CREATE INDEX ON step USING hnsw (error_vec  vector_cosine_ops);
```

The benchmark reuses the same tables: a task's result is the `run` rows for its two arms, so the dashboard and the eval report read from one place \[I\].

## Key algorithms and prompts

All four algorithms are designs of mine \[I\]; thresholds below are starting values to tune on the first 10 benchmark tasks, then freeze before the final A/B run so the result is honest.

### 1. Semantic loop guard (two stages)

Stage one is cheap math on every step; stage two is an LLM judge called only when stage one is suspicious, which keeps the judge's cost under about 5% of the run \[I\].

After each step:

1. **Normalize the error.** Strip file paths, line numbers, hex addresses, timestamps and UUIDs, keep the exception type and message. Store as `error_sig`, embed it.
2. **Embed the diff** of this step (file names plus changed lines, capped at 2 KB).
3. **Compute four signals** over a window of the last W = 6 steps:
   - `err_rep`: share of window steps whose error vector has cosine similarity ≥ 0.90 to this one. Catches the same failure in new words.
   - `diff_rep`: highest diff similarity to an earlier step, and a revert check (the workspace tree hash equals an earlier one). Catches undo-redo oscillation.
   - `no_progress`: 1 if tests passed has not gone up in the window, else 0.
   - `burn`: cost since the last progress step, divided by the forecast p50 cost.
4. **Score**, then call the judge if the score is at least 0.55.

```latex
\text{loop\_score} = 0.35\,\text{err\_rep} + 0.25\,\text{diff\_rep} + 0.25\,\text{no\_progress} + 0.15\,\min(1, \text{burn})
```

In week 2, replace the hand-set weights with a logistic regression fitted on steps you labeled "loop" or "not loop" from baseline runs. Report precision and recall, and how many steps earlier it fires than the OpenHands exact-match detector.

**Progress judge prompt** (cheap model, JSON out):

```
You are auditing an autonomous coding agent. Decide if it is making progress.
Task: {task_prompt}
Last {n} steps (action, error summary, files changed, tests passed/total):
{step_table}
Similar past failures from other runs: {top3_error_neighbors}

Answer in JSON only:
{"verdict": "progress" | "stalled" | "regressing",
 "evidence": "<one sentence citing step numbers>",
 "root_cause_guess": "<one sentence>",
 "suggested_change": "<one concrete different approach>"}
Rules: "stalled" means the same underlying problem for 3+ steps even if the wording or code differs.
"regressing" means tests passed went down or previously working files were broken.
```

**Actions:** `stalled` once → inject the judge's `suggested_change` as a hint into the agent. `stalled` twice, or `regressing` → recovery. Every action is an `intervention` row.

### 2. Cost and failure-risk forecast (RAG over past runs)

Before a run starts:

1. Embed the task prompt; retrieve the k = 8 nearest finished runs by cosine similarity from `run.prompt_vec`.
2. Weight each neighbor by its similarity; compute weighted p50 and p90 of cost and steps.
3. Failure risk = weighted failure rate, smoothed with a Beta(1, 1) prior so 2 neighbors do not give 0% or 100%.
4. Ask a cheap LLM to read the task and the 3 closest neighbors' summaries and adjust by at most ±30%, with one-line reasons (for example "needs auth and a database, neighbors did not"). Keep both the raw and adjusted numbers so you can show whether the LLM step helps.
5. Cold start (fewer than 5 neighbors above 0.6 similarity): fall back to a small linear model on prompt features: length, number of requirements, mentions of auth, database, payments, third-party APIs.

**Mid-run re-forecast:** after every step, remaining cost = p50 of neighbors' remaining cost from the same progress point. Show it live; stop the run if spend passes 1.5 × p90 (`budget_stop`).

**Measuring accuracy** (this is what makes it more than a guess): leave-one-out over all finished runs, compared with a naive baseline that predicts the global median.

| Metric | What it shows | Target to beat \[I\] |
| --- | --- | --- |
| Cost MAPE (p50 vs actual) | Typical % error of the estimate | Lower than the global-median baseline |
| p10 to p90 interval coverage | How often actual cost lands in the range | About 80% |
| Brier score of p\_fail | Calibration of failure risk | Lower than predicting the base rate |
| AUROC of p\_fail | Ranks risky tasks above safe ones | Above 0.70 |

### 3. Self-healing recovery

1. **Checkpoint:** after any step where tests passed is at least the best so far, `git commit` inside the workspace and store the sha.
2. **Rollback:** on trigger, `git reset --hard <best_sha>`.
3. **Summarize** the failed attempt with the prompt below.
4. **Restart** as a child run (`parent_run_id`) with the original task, the summary, and the next strategy from a ladder: (a) same model, new approach from the summary; (b) decompose into 2 or 3 subtasks and run them in order; (c) switch tier: up to the strong model if the cheap one stalled, down to cheap if the remaining budget is under the p50 forecast.
5. **Stop** after 2 restarts or at the budget cap, and report honestly that it failed and why. A clear early failure still saves credits.

**Failure summary prompt:**

```
An AI coding agent failed at this task. Write a handoff note for a fresh attempt.
Task: {task_prompt}
Steps taken (condensed): {steps}
Final errors: {errors}
State kept after rollback: {checkpoint_diff_stat}

Return JSON:
{"what_was_tried": ["..."], "why_it_failed": "...",
 "do_not_repeat": ["specific approaches or edits to avoid"],
 "recommended_plan": ["step 1", "step 2", "step 3"],
 "needs_stronger_model": true | false}
Be specific: name files, functions and commands. Under 200 words.
```

### 4. Smart model routing at the gateway

The agent always asks for one model name, `agentmeter-auto`. A LiteLLM pre-call hook looks up the router's current decision for that `run_id` and rewrites the model to `cheap` or `strong` \[I: check the hook API in LiteLLM's call-hooks docs on build day\]. Routing therefore works with any agent, without touching its code.

Policy v1 (rules):

- Start on `cheap` for reading, listing files, running tests and small edits.
- Use `strong` for the first plan and for any edit right after a failed test.
- Escalate to `strong` when the judge says `stalled` on `cheap`.
- Drop back to `cheap` after 3 progress steps in a row.

Policy v2 (week 3, optional): learn when escalation pays from the logged runs (success per dollar by step kind), and report it as a small ablation: router on versus off.

## Evaluation harness

The claim you want to make is "same tasks, same models, AgentMeter on versus off", with credits saved, success rate and wall time reported per task and in total. Everything here is a design \[I\].

**Task set: 36 tasks in three groups of 12.** Each task is a folder with a starter repo, a prompt written like an Emergent user would write it, and a hidden pytest or Playwright check that decides pass or fail.

| Group | Example tasks | Why it is in the set |
| --- | --- | --- |
| A. App building (Emergent-style) | Add login to a FastAPI + React todo app; add a Stripe-test checkout page; CSV import with validation | Matches what Emergent users actually ask for |
| B. Seeded bugs | Broken CORS, a failing migration, a React state bug, a wrong env var, a race in an async handler | Real-world failed-fix territory where agents loop |
| C. Loop traps | Contradictory requirements, a flaky test, a dependency that will not install, a vague one-line prompt | Built to trigger loops, so the guard has something to catch |

Optional credibility add-on: 10 tasks from SWE-bench Verified run through mini-swe-agent's batch mode, so a reviewer sees a public benchmark next to your custom one.

**Protocol.**

1. Two arms: `baseline` (OpenHands with its built-in stuck detector, strong model only, a hard cap of 60 steps) and `agentmeter` (everything on).
2. Each task runs **3 times per arm** with different seeds: 36 × 2 × 3 = 216 runs. Agents are noisy; one run per arm proves nothing.
3. Freeze all thresholds before the final run. Use 10 separate tasks for tuning so the test tasks stay unseen.
4. Record every run in the same tables the product uses.

**Metrics reported.**

- Success rate per arm, with a 95% bootstrap confidence interval.
- Cost per task and **cost per successful task** (the honest number: a cheap failure is not a win).
- Credits saved = baseline cost minus AgentMeter cost, paired by task, with a Wilcoxon signed-rank test.
- Wall time per task.
- Loop guard: precision and recall against hand-labeled loop steps, and steps saved versus the exact-match detector.
- Forecast accuracy: the four metrics in the forecast table above.
- Ablations (week 3): router off, recovery off, judge off, to show which part earns the savings.

**Cost of running it \[I\].** At a few cents to a dollar per run, 216 runs is roughly $40 to $150. Run 5 tasks first, measure, then decide on the full set or 2 seeds instead of 3.

## Build plan

Today you build the meter, a first loop guard and a 5-task A/B, which is already a demoable story. The next four weeks add forecasting, recovery, routing, the full 36-task benchmark and the polished dashboard. Time estimates are mine \[I\].

### Build today (about 6 to 8 hours)

Goal by tonight: one command runs 5 tasks with and without AgentMeter and prints a cost and success table, and a Streamlit page shows a run's steps with cost per step and loop alerts.

- [ ] **Hour 0 to 1: Infra.** `docker-compose.yml` with `pgvector/pgvector:pg17`, LiteLLM proxy and Langfuse. Two model groups in the LiteLLM config (`cheap`, `strong`). Confirm one curl call shows up with a cost in Langfuse.
- [ ] **Hour 1 to 2: Run one task.** OpenHands SDK script that runs a task in a Docker workspace with `base_url` pointed at the proxy and tags `run_id` and `step_no` on each call. If the SDK fights you for more than 45 minutes, switch to mini-swe-agent.
- [ ] **Hour 2 to 3: Meter.** LiteLLM `CustomLogger` callback writes `llm_call` rows; an SDK `callbacks` handler writes `step` rows with action, observation, error signature and git diff.
- [ ] **Hour 3 to 5: Loop guard v0.** fastembed vectors for errors and diffs, the `loop_score` formula, and a hard action: stop the run when the score passes 0.7 for 2 steps. Judge and recovery come later.
- [ ] **Hour 5 to 6: 5 tasks.** Write 5 tasks (2 app-building, 2 seeded bugs, 1 loop trap) with pytest checks. Run baseline and AgentMeter once each.
- [ ] **Hour 6 to 8: Show it.** Streamlit page: run list, per-step cost bars, loop score line, totals for both arms. Record a 60-second screen capture. Push to a public GitHub repo with a short README.

Cut list if time runs out: drop Langfuse (Postgres alone is enough for today), drop Streamlit (print the table to the terminal).

### Multi-week roadmap

1. **Week 1: Detect.** LLM progress judge, hint injection, error normalization tests, 15 tasks written. Gate: the guard flags at least one loop the exact-match detector misses, shown in a trace.
2. **Week 2: Predict.** Forecaster (k-NN + quantiles + LLM adjust + cold start), mid-run re-forecast and budget stop, leave-one-out accuracy report. Fit the loop-score weights by logistic regression. Gate: forecast beats the global-median baseline on cost MAPE.
3. **Week 3: Heal and route.** Checkpoints, rollback, failure summary, strategy ladder, gateway routing via `agentmeter-auto`. All 36 tasks written; 10 tuning tasks separate. Gate: recovery turns at least some baseline failures into passes.
4. **Week 4: Prove and polish.** Freeze thresholds, run the full 216-run A/B, ablations, React dashboard, a write-up with charts, a 3-minute demo video. Gate: a results table you would put on a resume line.

Stretch (week 5+): plug the gateway in front of a second agent (mini-swe-agent) to prove it is agent-agnostic, and add a public "forecast my prompt" page that estimates cost for any pasted task.

## Repo structure

One monorepo, Python backend in `agentmeter/`, dashboard in `web/`, tasks as data in `bench/` \[I\].

```
agentmeter/
├─ docker-compose.yml          # postgres+pgvector, litellm, langfuse, api, web
├─ litellm/
│  ├─ config.yaml              # model groups cheap/strong/agentmeter-auto, callbacks
│  └─ custom_callbacks.py      # meter (llm_call rows) + router pre-call hook
├─ agentmeter/
│  ├─ adapters/
│  │  ├─ openhands.py          # runs a task, emits Step events, pause/inject/stop
│  │  └─ miniswe.py            # fallback adapter, same interface
│  ├─ meter.py                 # step rows, git diff capture, error normalization
│  ├─ embed.py                 # fastembed wrapper
│  ├─ guard/
│  │  ├─ signals.py            # err_rep, diff_rep, no_progress, burn
│  │  ├─ score.py              # loop_score (hand weights, later fitted)
│  │  └─ judge.py              # LLM progress judge + prompt
│  ├─ forecast/
│  │  ├─ knn.py                # retrieval + weighted quantiles + Beta prior
│  │  ├─ adjust.py             # LLM adjustment, cold-start model
│  │  └─ evaluate.py           # leave-one-out MAPE, coverage, Brier, AUROC
│  ├─ recovery/
│  │  ├─ checkpoint.py         # git commit / reset in workspace
│  │  ├─ summarize.py          # failure summary prompt
│  │  └─ ladder.py             # strategy selection, restart limits
│  ├─ router/policy.py         # rules v1, writes decision per run_id
│  ├─ orchestrator.py          # the control loop tying it all together
│  ├─ api.py                   # FastAPI + SSE
│  └─ db/schema.sql
├─ bench/
│  ├─ tasks/<task_id>/{prompt.md, repo/, check/}   # 36 test + 10 tuning tasks
│  ├─ run_ab.py                # arms × seeds × tasks, parallel with a worker cap
│  └─ report.py                # stats, bootstrap CIs, charts, results.md
├─ web/                        # React + Vite + Recharts dashboard
├─ app_streamlit.py            # build-today dashboard
├─ tests/                      # unit tests for signals, normalization, forecast math
└─ README.md                   # results table first, then how to run
```

## Risks and mitigations

The biggest risk is a benchmark that shows no savings; the plan handles that by reporting cost per successful task honestly and by including loop-trap tasks where savings are expected \[I\].

| Risk | Likelihood \[I\] | Mitigation |
| --- | --- | --- |
| OpenHands SDK has no clean way to pause or inject a hint mid-run | Medium | Stop and restart as a child run (works with any agent); fall back to mini-swe-agent, whose loop you control fully |
| A/B shows small or no savings | Medium | Loop-trap group makes the effect visible; report cost per successful task and early-fail savings; ablations show which part helps |
| API spend runs over budget | Medium | Per-key `max_budget` in LiteLLM \[V\]; pilot 5 tasks first; 2 seeds instead of 3 |
| Too few past runs for the forecaster | High at first | Baseline runs seed the index; cold-start feature model; report accuracy only after 50+ runs |
| Judge false positives kill good runs | Medium | First stall only injects a hint; measure precision on labeled steps; freeze threshold on tuning tasks |
| Rollback loses good work | Low | Checkpoint only when tests did not get worse; keep the failed branch in git for inspection |
| Tasks are too easy or too hard | Medium | Pilot each task once on the baseline; keep tasks with a 30% to 80% baseline pass rate |
| Docker setup eats the day | Medium | Langfuse and React are on the cut list; Postgres + terminal table is enough for day one |
| Overclaiming in the pitch | Low if careful | Show confidence intervals and the failures; say "on my 36-task benchmark", not "saves X% for Emergent" |

## Demo script (3 minutes)

The demo runs one loop-trap task live with AgentMeter beside a recorded baseline run, then ends on the benchmark table. Record the live part in advance as a backup \[I\].

1. **0:00 to 0:20, the problem.** "Vibe-coding users pay per credit, and the most common complaint is credits burned while the agent loops on a fix that never works. Emergent shows usage, but not a forecast before you start." (Emergent's help page lists real-time usage monitoring but no pre-run estimate \[V\].)
2. **0:20 to 0:50, forecast.** Paste a task: "Add Google login to this app." The dashboard shows p50 $0.42, p90 $1.10, failure risk 35%, and the 3 similar past runs it used.
3. **0:50 to 1:40, the loop.** Start both arms. The baseline (recorded) keeps rewriting the OAuth callback; its cost line keeps climbing. On the AgentMeter side, the loop score rises, the judge says "stalled: same redirect\_uri mismatch for 4 steps", a hint is injected, then a rollback and restart with the failure summary on screen.
4. **1:40 to 2:10, recovery.** The restarted run passes the check. Show the cost: AgentMeter total versus baseline at the same moment.
5. **2:10 to 2:40, the proof.** Benchmark page: success rate and cost per successful task for both arms with confidence intervals, forecast accuracy, and the ablation bars.
6. **2:40 to 3:00, close.** "It sits at the LLM gateway, so it works with any agent, including yours. Here is the repo and the full results."

The dollar figures in step 2 are placeholders; use your real numbers.

## How to pitch it to Emergent

Lead with their users' pain and your measured result, not the tech. Emergent's own help page says credits are spent on building and testing, scale with job complexity, and expire monthly, with usage shown in real time but no estimate before a run \[V\] ([plans and credits](https://help.emergent.sh/plans-and-credits)). The user complaints behind this are in the earlier [research doc](https://claude.ai/artifact/CpmYbCrEpf7obANpZQccb3).

**Cold message or cover-letter paragraph (fill in your numbers):**

> I built AgentMeter, a harness for AI coding agents that targets the complaint I saw most from Emergent users: credits lost to loops and failed fixes. It forecasts a task's cost and failure risk from similar past runs, detects loops semantically rather than by exact repeats, rolls back and retries with a new plan, and routes steps between cheap and strong models. On a 36-task benchmark with 3 seeds per arm, it cut cost per successful task by X% and raised success from Y% to Z%, and its cost forecast landed within its p10 to p90 range W% of the time. Repo, results and a 3-minute demo: \[links\].

**Talking points for an interview \[I\]:**

- **Product sense:** you chose the problem from user complaints, and you report cost per *successful* task, which is what users feel.
- **Engineering:** gateway-level metering and routing works with any agent; you can explain why exact-match stuck detection misses paraphrased loops.
- **Rigor:** frozen thresholds, separate tuning tasks, seeds, confidence intervals, ablations, and forecast calibration.
- **Honesty:** show the tasks where it failed and why. Teams that ship agents value this more than a perfect chart.
- **Fit:** offer a concrete next step, such as "a pre-run cost estimate shown before the user hits Build", phrased as an idea, since you have not seen their internals.

**Where to send it \[I\]:** the Emergent careers page or a founder or engineer on LinkedIn or X, with the demo video as the first link. Keep the message under 120 words.

## Sources

Opened this session, as of December 10, 2026:

- [OpenHands main repo](https://github.com/OpenHands/OpenHands): MIT, 94k stars
- [OpenHands Software Agent SDK](https://github.com/OpenHands/software-agent-sdk): MIT, headless `Conversation`, Docker workspaces
- [OpenHands stuck detector docs](https://docs.openhands.dev/sdk/guides/agent-stuck-detector): five patterns, `callbacks`, `LLM(base_url=...)`
- [mini-swe-agent](https://github.com/SWE-agent/mini-swe-agent): MIT, litellm, bash-only, batch mode
- [bolt.diy](https://github.com/stackblitz-labs/bolt.diy): MIT, WebContainers, no new features planned
- [LiteLLM cost tracking](https://docs.litellm.ai/docs/proxy/cost_tracking): spend logs, tags, `max_budget`
- [LiteLLM logging](https://docs.litellm.ai/docs/proxy/logging): Langfuse callback, `CustomLogger`
- [Langfuse](https://github.com/langfuse/langfuse): MIT except `ee`, Docker Compose self-host
- [fastembed](https://github.com/qdrant/fastembed): Apache-2.0, bge-small 384-dim, CPU
- [pgvector](https://github.com/pgvector/pgvector): `<=>` cosine, HNSW
- [Emergent plans and credits](https://help.emergent.sh/plans-and-credits)
