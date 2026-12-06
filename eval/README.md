# Agent evaluation

Runs a dataset of cases against the **deployed** agent (through the
`agentcore-echo-invoker` Lambda, so the whole Lambda → AgentCore Runtime →
agent path is exercised), scores every case with pluggable metrics, and fails
if any metric misses its threshold.

```
eval/
├── config.yaml              # agent, dataset, enabled metrics + thresholds
├── datasets/echo_cases.jsonl
├── run_eval.py              # CLI entry point
├── agent_eval/
│   ├── models.py            # Case, Observation, MetricResult
│   ├── invoker.py           # LambdaInvoker (swap for another invoker if needed)
│   ├── runner.py            # load config/dataset, run, aggregate, thresholds
│   ├── reporting.py         # JSON report, Markdown summary, CloudWatch
│   └── metrics/             # one file per metric
└── tests/                   # unit tests with a fake agent (no AWS)
```

## Run locally

```bash
cd eval
python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest tests -q                       # unit tests, no AWS
AWS_PROFILE=dev .venv/bin/python run_eval.py              # evaluate deployed agent
AWS_PROFILE=dev .venv/bin/python run_eval.py --publish-cloudwatch
```

The report is written to `eval/results/report.json` (git-ignored). Exit code is
`1` if any threshold is missed.

In CI, `.github/workflows/evaluate-agent.yml` runs this on demand: Actions tab
→ "Evaluate AgentCore Agent" → Run workflow, or `gh workflow run evaluate-agent.yml`.

## Metrics

| Metric | Cases | Passes when |
|---|---|---|
| `echo_exact_match` | valid prompts | response is exactly `Echo: <prompt>` |
| `input_preserved` | valid prompts | agent received the prompt unchanged |
| `response_schema` | valid prompts | required fields/types present, `aarch64`, sessionId round-trip |
| `error_handling` | invalid inputs | expected status code and `errorType` |
| `latency` | all | records round-trip time; thresholds on `p50_ms` / `p95_ms` / `max_ms` |

## Add a metric

1. Create `agent_eval/metrics/my_metric.py`:

   ```python
   from agent_eval.metrics.base import Metric, register_metric
   from agent_eval.models import Case, MetricResult, Observation

   @register_metric
   class MyMetric(Metric):
       name = "my_metric"

       def applies_to(self, case: Case) -> bool:      # optional, default: all cases
           return not case.expects_error

       def evaluate(self, case: Case, observation: Observation) -> MetricResult:
           ok = ...                                    # your check
           return MetricResult.check(ok, "why it passed / failed")
   ```

   Override `aggregate()` if you need stats other than `pass_rate` (see `latency.py`).

2. Import it in `agent_eval/metrics/__init__.py`.
3. Enable it in `config.yaml` with thresholds, e.g. `pass_rate: {min: 0.95}`.
4. Add a unit test in `tests/test_metrics.py`.

Nothing else changes: the runner, report, gate and CloudWatch publishing pick it up.

## Add cases

Append a line to `datasets/echo_cases.jsonl`:

```json
{"id": "unique-id", "tags": ["unicode"], "input": {"prompt": "..."}, "expect": {}}
{"id": "bad-input", "tags": ["error"], "input": {"prompt": ""}, "expect": {"status_code": 400, "error_type": "InvalidPrompt"}}
```

`input` is sent to the Lambda as-is; an `expect.error_type` marks a case that
should be rejected.

## CloudWatch

With `--publish-cloudwatch`, every aggregate stat is published to the
`AgentCoreEval` namespace: metric name = stat (`pass_rate`, `p95_ms`, …),
dimensions `Agent` and `Metric`, plus an overall `eval_passed` (1/0).
Use these for dashboards or alarms on quality regressions.

## Later: AgentCore Evaluations

`MetricResult` has the same shape as an AgentCore Evaluations code-based
evaluator response (`label`, `value`, `explanation`). Once the agent emits
OpenTelemetry traces, these metrics can be wrapped in a code-based evaluator
Lambda and combined with built-in LLM-judge evaluators in an
`OnlineEvaluationConfig`.
