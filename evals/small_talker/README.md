# Agent evaluation

Runs a dataset of cases against the **deployed** small-talker (through the
`agentcore-small-talker-invoker` Lambda, so the whole Lambda → AgentCore
Runtime → agent path is exercised), scores every case with pluggable metrics,
and fails if any metric misses its threshold.

```
evals/small_talker/
├── config.yaml                      # agent, judge, dataset, metrics + thresholds
├── datasets/small_talker_cases.jsonl
├── run_eval.py                      # CLI entry point
├── agent_eval/
│   ├── models.py                    # Case, Observation, MetricResult
│   ├── judge.py                     # one Bedrock call shared by the two judge metrics
│   ├── categories.py
│   ├── invoker.py                   # LambdaInvoker
│   ├── runner.py
│   ├── reporting.py                 # JSON report, Markdown summary, CloudWatch
│   └── metrics/
└── tests/                           # unit tests; Bedrock is mocked
```

## Run locally

```bash
cd evals/small_talker
python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest tests -q                       # unit tests, no AWS
AWS_PROFILE=dev .venv/bin/python run_eval.py              # evaluate deployed agent
AWS_PROFILE=dev .venv/bin/python run_eval.py --category pun
AWS_PROFILE=dev .venv/bin/python run_eval.py --publish-cloudwatch
```

The report is written to `evals/small_talker/results/report.json` (git-ignored). Exit code is
`1` if any threshold is missed.

Nova Micro model access must be enabled in `ap-southeast-2`. The CodeBuild
runner role is allowed to call `amazon.nova-micro-v1:0`.

In CI, `.github/workflows/evaluate-agent.yml` runs this on demand. The Lambda
name is only `agent.function_name` in `config.yaml` (`agentcore-small-talker-invoker`).
`main` still points that field at `agentcore-echo-invoker`, which has been
deleted, so the workflow must be started from this branch:

```bash
gh workflow run evaluate-agent.yml --ref <branch> -f agent=small_talker -f category=all -f publish_cloudwatch=true
```

GitHub shows the Run workflow button only after this `workflow_dispatch`
workflow exists on the default branch. It already does. The category input
limits success cases; error cases still run. `publish_cloudwatch` defaults to true.

## Metrics

| Metric | Cases | Passes when |
|---|---|---|
| `llm_judge` | valid categories | Bedrock scores funniness (jokes) or engagement and appropriateness (ice-breakers) from 1 to 5, at or above `judge.pass_threshold` |
| `category_adherence` | valid categories | the same judge says the text is actually that category |
| `format_check` | valid categories | one line for a joke, one or two lines for an ice-breaker |
| `response_schema` | valid categories | `category`, `kind`, `text`, agent name, `aarch64`, sessionId round-trip |
| `error_handling` | invalid inputs | expected status code and `errorType` (`InvalidPrompt`, `InvalidCategory`, `InvalidSessionId`) |
| `latency` | all | round-trip time; thresholds on `p50_ms` / `p95_ms` / `max_ms` |

`judge.pass_threshold` in `config.yaml` is the per-case bar (default 3).
`llm_judge` also publishes `mean_score`. The pass-rate gates on the two judge
metrics are 0.8 because scores move from call to call. Format, schema, and
error handling stay at 1.0.

The two judge metrics share one Bedrock call. Unit tests patch
`agent_eval.judge.converse` and do not call AWS.

## Add a metric

1. Create `agent_eval/metrics/my_metric.py` with a `@register_metric` class.
2. Import it in `agent_eval/metrics/__init__.py`.
3. Enable it in `config.yaml`.
4. Add a unit test in `tests/test_metrics.py`.

## Add cases

Append a line to `datasets/small_talker_cases.jsonl`:

```json
{"id": "joke-extra", "tags": ["joke"], "input": {"prompt": "a keyboard", "category": "tech"}, "expect": {}}
{"id": "bad-category", "tags": ["error"], "input": {"prompt": "hi", "category": "limerick"}, "expect": {"status_code": 400, "error_type": "InvalidCategory"}}
```

`input` is sent to the Lambda as-is. An `expect.error_type` marks a case that
should be rejected. Cover every category when you add a new one: `pun`, `dad`,
`tech`, `wordplay`, `absurd`, `meeting-opener`, `team-standup`, `networking`,
`first-day`.

## CloudWatch

With `--publish-cloudwatch`, every aggregate stat is published to the
`AgentCoreEval` namespace: metric name = stat (`pass_rate`, `mean_score`,
`p95_ms`, …), dimensions `Agent` (`small-talker`) and `Metric`, plus an
overall `eval_passed` (1/0).

## Online evaluation

The application stack also creates an AgentCore online evaluation
(`small_talker_funniness` / `small_talker_online`) so the same kind of score
shows up in CloudWatch Omni. That path is separate from this dataset.
See the root README.
