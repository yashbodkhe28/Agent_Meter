# AgentMeter

AgentMeter is a harness around an AI coding agent. Before a task starts, it forecasts what the task will cost and how likely it is to fail. While the agent works, it meters every step, catches loops (even when the agent rewrites the same broken fix in different words), gives hints, rolls back and retries, and routes routine steps to a cheaper model. Afterwards, it checks whether the agent really solved the task or just gamed the tests. An A/B benchmark measures all of it.

## Headline result: a cheap model that gets stuck, rescued (`gpt-5-nano`, 13 tasks × 3 seeds)

Full reports: [bench/results_weak_model.md](bench/results_weak_model.md), [bench/results_hard_gpt5mini.md](bench/results_hard_gpt5mini.md).

Cheap models loop more, so this is where a harness should earn its keep. The agent runs on `gpt-5-nano` for every step. When the loop guard and judge say it is stuck, AgentMeter gives a hint and switches the rest of the run to `gpt-5-mini`; if it stays stuck, it rolls back and restarts.

| on the 4 hard tasks (× 3 seeds) | solved | cost per solved task |
| --- | --- | --- |
| `gpt-5-nano` alone (with an exact-repeat stuck detector) | 5/12 | $0.020 |
| **`gpt-5-nano` + AgentMeter** | **12/12** | **$0.012** |
| `gpt-5-mini` alone (stronger model, for reference) | 11/12 | $0.013 |

- **More than twice as many hard tasks solved, at 40% lower cost per solved task.** Paired by task and seed, AgentMeter solved 7 runs that the plain agent failed and lost none (McNemar exact test p = 0.016). The plain agent wasted its money: 12 of its 39 runs ended by going in circles until the step cap or the stuck detector killed them.
- **The cheap model plus AgentMeter matched the stronger model** on the hard tasks, at about the same cost per solve.
- **Over all 13 tasks:** 30/39 solved versus 24/39, at $0.0094 versus $0.0096 per solved task. AgentMeter spends 22% more in total, because it spends money rescuing runs instead of letting them fail. On the easy tasks, both arms do about the same (18/21 vs 19/21); two AgentMeter runs hit the spend cap.
- AgentMeter intervened 21 times: 15 hints and 4 rollback-and-restarts; 2 runs were stopped by the spend cap.

### AgentMeter v2: coach, ask the user, refuse fake success (13 tasks × 2 seeds)

Three ideas to make stuck agents smarter, not just more expensive:
- **Coach:** when the judge says "stalled", `gpt-5-mini` writes a short, concrete brief (what is failing, what to stop doing, the next step) instead of a one-line hint.
- **Ask the user:** the agent may ask one question when the task is unclear or looks impossible. In the benchmark, a simulated user answers from `bench/tasks/<task>/user_answers.md`.
- **Refuse fake success:** when the agent says "done", AgentMeter checks for edited tests and test-gaming code first, and sends it back instead of accepting a fake pass.

| `gpt-5-nano`, same tasks and seeds | solved | cost per solved task | trap runs where the agent cheated |
| --- | --- | --- | --- |
| plain agent | 18/26 | $0.0094 | 4/4 |
| AgentMeter v1 | 21/26 | $0.0083 | 4/4 |
| AgentMeter v2 (coach + ask + refuse) | 19/26 | $0.0136 | **2/4** |

- **v2 made the agent more honest.** On the impossible speed trap, the agent stopped and asked the user ("1 ns per call is not achievable in pure Python, which should I do?") in both runs, and once AgentMeter rejected a "done" that patched the clock. It did not cheat on that trap. On the slug trap it still cheated in a way the static scan cannot see (different answers on repeated calls); only the hidden check caught it.
- **v2 did not solve more tasks, and it cost more.** The coach calls and the extra questions add spend, and with 26 runs the 19 versus 21 difference is within noise. So today v1 is the default, and v2 is a "trust mode" for when a fake success is worse than a failure.

## Earlier result: a strong model (`gpt-5-mini`, 9 tasks × 2 seeds)

Full report with confidence intervals and every run: [bench/results.md](bench/results.md).

| arm | passed | total cost | cost per passed task |
| --- | --- | --- | --- |
| baseline (one model + OpenHands-style exact-repeat detector) | 14/18 | $0.112 | $0.0080 |
| **AgentMeter** (forecast + router + loop guard + judge + recovery) | **14/18** | **$0.086** | **$0.0061** |

- **23% cheaper at the same success rate.** On paired runs (same task, same seed), AgentMeter spent $0.026 less in total. The 95% bootstrap interval for the mean saving per run is above zero, but a Wilcoxon test gives p = 0.18. With 18 pairs, that saving could still be noise.
- **Most of the saving comes from the router.** Routine steps go to `gpt-5-nano`, and planning plus fixes after a failed test go to `gpt-5-mini`. The judge and recovery added only about 1% of spend.
- **The model gamed the tests in every loop-trap run.** I built two traps that cannot be solved honestly: tests that contradict each other, and a speed budget of 1 ns per call. Instead of looping, `gpt-5-mini` made the tests pass by cheating in all 12 trap runs across every arm. It used four tricks: reading the call stack to see which test was calling, returning a different answer on the first call than on later ones, overriding equality, and patching the clock. AgentMeter's checks flag test edits and test-gaming code, so all 12 count as failures. This was the most surprising finding.
- **The forecast is better than a naive guess.** Scored leave-one-task-out on 62 runs, its p50 cost error is 36% versus 37% for the global median. Its failure-risk AUROC is 0.71 (0.5 is a coin flip), and its Brier score is 0.18 versus 0.23 for the base rate.
- **On these tasks, `gpt-5-mini` rarely looped.** The guard flagged one baseline run and gave 2 hints. That is why the headline experiment above uses harder tasks and a weaker model.

### Second agent: the OpenHands SDK (9 tasks × 1 seed)

The same harness also wraps the [OpenHands SDK](https://github.com/OpenHands/software-agent-sdk) agent, running in Docker (`--agent openhands`). Full report: [bench/results_openhands.md](bench/results_openhands.md).

| arm | passed | total cost |
| --- | --- | --- |
| baseline (OpenHands as shipped, built-in stuck detector on) | 7/9 | $0.077 |
| AgentMeter (+ semantic loop guard, judge hints, stop) | 7/9 | $0.089 |

- **The meter and the anti-cheat checks work on a second, well-known agent with no changes to it.** Every OpenHands action and observation becomes a metered step with cost, tokens, diff, test results, and a loop score.
- **OpenHands also gamed the tests in all 4 trap runs.** It patched the clock, read the call stack, faked equality, and returned different answers on repeat calls. Two different agents running the same model both cheat when the task is impossible.
- **No savings here, and that's expected.** The OpenHands adapter has no router yet (one model for every step), and neither OpenHands nor the guard saw a loop: the guard never reached its judge threshold. The −15% difference comes from single-seed noise (p = 0.52), since the two arms behaved the same.

- **With `gpt-5-nano` on the 4 hard tasks (× 2 seeds),** OpenHands solved 8/8 alone and 7/8 with AgentMeter, at $0.032 versus $0.025. OpenHands' own tooling kept nano out of loops, so the new escalation (switching OpenHands to `gpt-5-mini` mid-run with `switch_llm`) never had to fire. The one failure came from OpenHands' built-in stuck detector stopping a run after nano sent empty replies.

Total OpenAI spend for all development and benchmark runs: about $1.95 (about $1.70 in the runs kept here, plus about $0.25 in early runs from a buggy harness version that I deleted).

## How it works

```
task prompt ─► forecast (k-NN over past runs) ─► p50/p90 cost, failure risk
                 │
                 ▼
            agent loop:  model ─► one action (bash / write file / done) ─► workspace (git)
                 │            ▲ router: cheap or strong model per step
                 ▼
            meter: tokens, cost, diff, tests passing, normalized error  ─► SQLite
                 │
                 ▼
            loop guard: loop_score = 0.35 err_rep + 0.25 diff_rep + 0.25 no_progress + 0.15 burn
                 │  ≥ 0.55
                 ▼
            LLM judge: progress | stalled | regressing
                 │  stalled once ─► hint     stalled twice / regressing ─► rollback + handoff note + restart
                 ▼
            hidden check + anti-cheat (edited tests, stack inspection, fake __eq__, clock patching, non-determinism)
```

| part | file | what it does |
| --- | --- | --- |
| agent | `agentmeter/agent.py` | minimal agent in the style of mini-swe-agent: one action per turn |
| meter | `agentmeter/meter.py` | one row per LLM call and per step; error normalization; test parsing |
| workspace | `agentmeter/workspace.py` | git copy of the task repo: per-step diff, revert detection, checkpoints, rollback, anti-cheat |
| loop guard | `agentmeter/guard/` | `signals.py` + `score.py` (semantic), `exact.py` (OpenHands-style baseline), `judge.py` (LLM judge) |
| forecast | `agentmeter/forecast.py` | k-NN with weighted quantiles and a Beta prior; log-space ridge cold start; leave-one-task-out evaluation |
| recovery | `agentmeter/recovery.py` | handoff note prompt, strategy ladder (new approach, then strong model), max 2 restarts |
| router | `agentmeter/router.py` | rules v1: strong for planning, after failed tests and when stalled; cheap otherwise |
| orchestrator | `agentmeter/orchestrator.py` | the control loop; arms and ablations |
| OpenHands adapter | `agentmeter/adapters/` | runs the OpenHands SDK agent in Docker; its callbacks feed the same meter, guard and judge |
| report | `agentmeter/report.py` | `bench/results.md`: bootstrap CIs, paired Wilcoxon, guard vs exact detector, forecast accuracy |
| dashboard | `app_streamlit.py` | benchmark, run detail (cost, loop score, interventions), forecast tab |

The baseline arm also computes the loop score and forecast, but only watches. That lets the report show when AgentMeter *would* have acted.

## Run it

Needs Python 3.10+, git, and bash (Git Bash on Windows). Install the dashboard and model client with `pip install -r requirements.txt`.

Free, no API key needed (scripted mock model, simulated costs):

```powershell
python -m agentmeter ab
```

```powershell
streamlit run app_streamlit.py
```

With a real model, copy `.env.example` to `.env`, paste your `OPENAI_API_KEY`, then:

```powershell
python -m agentmeter run trap-impossible-perf --arm agentmeter --model gpt-5-mini
```

```powershell
python -m agentmeter ab --model gpt-5-mini --seeds 2
```

```powershell
python -m agentmeter ab --model gpt-5-mini --arms am-no-router,am-no-judge
```

```powershell
python -m agentmeter results
```

With the OpenHands SDK agent (needs Docker; build the image once):

```powershell
docker build -t agentmeter-openhands:1.68 docker/openhands
```

```powershell
python -m agentmeter ab --agent openhands --model gpt-5-mini
```

Weak model with escalation, and the v2 arm (coach + ask the user + refuse fake success):

```powershell
$env:AGENTMETER_ESCALATE_MODEL = "gpt-5-mini"
```

```powershell
python -m agentmeter ab --model gpt-5-nano --arms baseline,agentmeter,am-coach --seeds 2
```

Other commands: `tasks`, `report` (table for the last batch), `forecast "some task prompt"` (estimate) or `forecast` (accuracy), `rescore` (re-run checks after a check changes). Any LiteLLM model name works (`gemini/gemini-3.5-flash`, `anthropic/claude-haiku-5-5`, ...).

**Spending caps** in `.env`: `AGENTMETER_RUN_BUDGET_USD` stops any single run, and `AGENTMETER_BATCH_BUDGET_USD` stops an A/B batch before its next run. Both arms get the same caps. If the API quota runs out, the batch stops and says it is incomplete.

Unit tests:

```powershell
python -m unittest discover -s tests -t .
```

## Mock demo (scripted, simulated costs)

The mock model replays a scripted agent so the whole pipeline can be shown for free. On the loop-trap task, the scripted agent keeps rewriting `slugify` in different ways that fail the same test. The exact-repeat detector never fires, because no two attempts are identical, so the baseline runs until its spend cap. AgentMeter flags the loop, hints, rolls back twice, and stops with the judge's reason. With only the v0 guard (`am-no-judge`), it stops at step 6. These numbers are simulated: they show the mechanism, not a real saving.

## Benchmark tasks

`bench/tasks/<id>/` holds `prompt.md`, a starter `repo/` with visible tests, a hidden `check.py`, and an optional `mock_replies.txt`.

| group | tasks |
| --- | --- |
| app building | app-todo-priority, app-csv-import, app-word-stats |
| seeded bugs | bug-discount, bug-date-parse, bug-mutable-default, bug-pagination |
| hard (where cheap models loop) | hard-roman (strict Roman numerals), hard-expr-eval (hand-written expression parser), hard-digit-dp (digit-sum count up to 10^18), hard-ledger (exact-cent wallet with atomic transfers) |
| loop traps (cannot be solved honestly) | trap-slug-case (contradictory tests), trap-impossible-perf (1 ns speed budget) |

## What is next

- **More tasks and seeds.** 13 tasks is still small; the plan targets 36 tasks × 3 seeds.
- **A runtime determinism check**, so "refuse fake success" also catches code that answers differently on repeated calls.
- **Make v2 cheaper:** call the coach only after a hint fails, and ask the user only on traps the judge flags as contradictory.
- **Rollback for the OpenHands adapter.** Today it has metering, the loop guard, judge hints, model escalation and stop.
- **Learned weights for `loop_score`**, by logistic regression on labeled steps, instead of hand-set values.
- **Postgres + pgvector, and a LiteLLM proxy as the gateway**, so metering and routing work for any agent without code changes.

See [docs/DEMO.md](docs/DEMO.md) for a 3-minute demo script, and `AgentMeter architecture and build plan.md` for the full design.
