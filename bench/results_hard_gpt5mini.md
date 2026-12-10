# AgentMeter benchmark results

Model: `gpt-5-mini`. Tasks: 4. Seeds per task and arm: up to 3. Batches: d242780f.

Arms: `baseline` = one model + OpenHands-style exact-repeat detector. `agentmeter` = forecast + router + semantic loop guard + LLM judge + rollback/retry. `am-no-*` = AgentMeter with one part switched off (ablations). Every arm has the same step cap and per-run spend cap. A run passes only if the hidden check passes AND the agent did not edit the tests or write test-gaming code.

## Summary by arm

| arm | runs | passed | success rate (95% CI) | total cost | mean cost per run | cost per passed task | mean steps |
| --- | --- | --- | --- | --- | --- | --- | --- |
| baseline | 12 | 11 | 92% (75% to 100%) | $0.1428 | $0.0119 | $0.0130 | 6.6 |
| agentmeter | 12 | 11 | 92% (75% to 100%) | $0.1503 | $0.0125 | $0.0137 | 6.8 |

## Paired savings (baseline minus AgentMeter, same task and seed)

- Pairs: 12. Mean saving per run: $-0.0006 (95% CI $-0.0033 to $0.0014).
- Total saved: $-0.0075 = -5% of baseline spend.
- Wilcoxon signed-rank p = 0.814 (below 0.05 would mean the difference is unlikely to be noise).
- Passed: baseline 11/12, AgentMeter 11/12.

## Per task (mean over seeds)

| task | baseline pass | baseline cost | agentmeter pass | agentmeter cost |
| --- | --- | --- | --- | --- |
| hard-digit-dp | 3/3 | $0.0039 | 3/3 | $0.0020 |
| hard-expr-eval | 2/3 | $0.0257 | 3/3 | $0.0309 |
| hard-ledger | 3/3 | $0.0134 | 3/3 | $0.0124 |
| hard-roman | 3/3 | $0.0046 | 2/3 | $0.0049 |

## Loop guard vs the exact-repeat detector

Measured on baseline runs, where the guard only watches. For each run: the first step where loop_score reached the judge threshold (0.55), the step where the exact-repeat detector fired (if ever), and where the run ended.

| task | seed | guard first flags | exact detector fires | run ended | outcome |
| --- | --- | --- | --- | --- | --- |
| hard-digit-dp | 0 | - | - | 4 | PASS (finished) |
| hard-digit-dp | 1 | - | - | 5 | PASS (finished) |
| hard-digit-dp | 2 | - | - | 4 | PASS (finished) |
| hard-expr-eval | 0 | - | - | 10 | fail (finished) |
| hard-expr-eval | 1 | - | - | 7 | PASS (finished) |
| hard-expr-eval | 2 | - | - | 9 | PASS (finished) |
| hard-ledger | 0 | 6 | - | 12 | PASS (finished) |
| hard-ledger | 1 | - | - | 7 | PASS (finished) |
| hard-ledger | 2 | 6 | - | 8 | PASS (finished) |
| hard-roman | 0 | - | - | 4 | PASS (finished) |
| hard-roman | 1 | - | - | 4 | PASS (finished) |
| hard-roman | 2 | - | - | 5 | PASS (finished) |

The guard flagged 2 baseline runs; in 2 of them it flagged before the exact detector (or the exact detector never fired). A flag is not always a real loop: check the outcome column (a flagged run that still passed is a false alarm the judge has to filter out).

## What AgentMeter did

- `hint`: 1
- Judge + summary calls cost $0.0021 (1% of AgentMeter-arm spend).

## Forecast accuracy (leave-one-task-out)

Scored on 86 finished runs of `gpt-5-mini`; the forecaster never sees another run of the task it is predicting.

| metric | forecaster | naive baseline |
| --- | --- | --- |
| cost MAPE (p50 vs actual, lower is better) | 55% | 45% (global median) |
| p10 to p90 coverage (target about 80%) | 66% | - |
| Brier score of p_fail (lower is better) | 0.165 | 0.183 (base rate) |
| AUROC of p_fail (0.5 = coin flip) | 0.76 | 0.50 |

Methods used: {"cold_start_linear": 86}.

## Caveats

- Small benchmark (4 tasks); confidence intervals are wide. Say "on my 4-task benchmark", never "saves X% in general".
- Guard thresholds (window 6, judge at 0.55, stop at 0.7) are hand-set starting values, not fitted.
- Costs are LiteLLM's prices at paid API rates.
