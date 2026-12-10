import json
from unittest.mock import MagicMock

import pytest

from agent_eval import judge
from agent_eval.categories import ALL_CATEGORIES
from agent_eval.invoker import LambdaInvoker
from agent_eval.reporting import publish_cloudwatch, to_markdown
from agent_eval.runner import (
    check_thresholds,
    load_config,
    load_dataset,
    run_evaluation,
    select_cases,
)
from conftest import FakeSmallTalkerInvoker


@pytest.fixture(autouse=True)
def stub_judge(monkeypatch):
    judge.clear()
    monkeypatch.setattr(
        "agent_eval.judge.converse",
        lambda client, model_id, prompt: '{"score": 5, "adheres": true, "reason": "fits the category"}',
    )
    yield
    judge.clear()


@pytest.fixture
def config(eval_dir):
    return load_config(eval_dir / "config.yaml")


@pytest.fixture
def cases(config):
    return load_dataset(config.dataset)


# ---------- config and dataset ----------

def test_config_enables_small_talker_metrics(config):
    assert [s.metric.name for s in config.metrics] == [
        "llm_judge",
        "category_adherence",
        "format_check",
        "response_schema",
        "error_handling",
        "latency",
    ]
    assert config.function_name == "agentcore-small-talker-invoker"
    assert config.agent_name == "small-talker"
    assert config.judge_model_id == "amazon.nova-micro-v1:0"
    assert config.judge_pass_threshold == 3


def test_dataset_covers_every_category_and_edges(cases):
    success = [case for case in cases if not case.expects_error]
    assert {case.category for case in success} == ALL_CATEGORIES
    assert any(case.id == "error-unknown-category" for case in cases)
    assert any(case.id == "error-empty-prompt" for case in cases)
    assert {"joke", "ice-breaker", "error", "session", "edge"} <= {
        tag for case in cases for tag in case.tags
    }


def test_dataset_rejects_duplicate_ids(tmp_path):
    path = tmp_path / "dup.jsonl"
    line = json.dumps({"id": "x", "input": {"prompt": "a"}})
    path.write_text(f"{line}\n{line}\n")
    with pytest.raises(ValueError, match="Duplicate"):
        load_dataset(path)


def test_select_cases_keeps_one_category_and_errors(cases):
    selected = select_cases(cases, "dad")
    assert {case.category for case in selected if not case.expects_error} == {"dad"}
    assert any(case.expects_error for case in selected)
    assert select_cases(cases, "all") == cases
    with pytest.raises(ValueError, match="limerick"):
        select_cases(cases, "limerick")


# ---------- end-to-end with a fake agent ----------

def test_full_dataset_passes_against_correct_agent(config, cases):
    invoker = FakeSmallTalkerInvoker()
    report = run_evaluation(config, cases, invoker)

    assert report.passed, to_markdown(report)
    # warm-up call + one per case
    assert len(invoker.calls) == len(cases) + config.warmup_invocations


def test_extra_lines_fail_the_format_gate(config, cases):
    report = run_evaluation(config, cases, FakeSmallTalkerInvoker(extra_lines=2))

    assert not report.passed
    failed = {m.name for m in report.metrics if not m.passed}
    assert failed == {"format_check"}

    markdown = to_markdown(report)
    assert "❌ FAILED" in markdown
    assert "Failed cases" in markdown


def test_slow_agent_fails_latency(config, cases):
    report = run_evaluation(config, cases, FakeSmallTalkerInvoker(latency_ms=40000))
    latency = next(m for m in report.metrics if m.name == "latency")
    assert latency.failures == ["p95_ms=40000 > max 30000"]


def test_low_scores_fail_the_judge_gate(config, cases, monkeypatch):
    monkeypatch.setattr(
        "agent_eval.judge.converse",
        lambda client, model_id, prompt: '{"score": 1, "adheres": true, "reason": "not funny"}',
    )
    judge.clear()
    report = run_evaluation(config, cases, FakeSmallTalkerInvoker())
    scored = next(m for m in report.metrics if m.name == "llm_judge")
    assert not scored.passed
    assert any(failure.startswith("pass_rate=") for failure in scored.failures)
    assert any(failure.startswith("mean_score=") for failure in scored.failures)


# ---------- thresholds ----------

def test_check_thresholds():
    stats = {"pass_rate": 0.9, "p95_ms": 100.0}
    assert check_thresholds(stats, {"pass_rate": {"min": 0.8}}) == []
    assert check_thresholds(stats, {"pass_rate": {"min": 1.0}}) == ["pass_rate=0.9 < min 1"]
    assert check_thresholds(stats, {"p95_ms": {"max": 50}}) == ["p95_ms=100 > max 50"]
    assert check_thresholds(stats, {"missing": {"min": 1}}) == ["missing not available"]


# ---------- CloudWatch ----------

def test_publish_cloudwatch_sends_every_stat(config, cases):
    report = run_evaluation(config, cases, FakeSmallTalkerInvoker())
    client = MagicMock()

    count = publish_cloudwatch(report, "AgentCoreEval", client)

    sent = [d for call in client.put_metric_data.call_args_list for d in call.kwargs["MetricData"]]
    assert count == len(sent)
    assert all(call.kwargs["Namespace"] == "AgentCoreEval" for call in client.put_metric_data.call_args_list)

    overall = next(d for d in sent if d["MetricName"] == "eval_passed")
    assert overall["Value"] == 1.0

    p95 = next(d for d in sent if d["MetricName"] == "p95_ms")
    assert p95["Unit"] == "Milliseconds"
    assert {"Name": "Metric", "Value": "latency"} in p95["Dimensions"]
    assert {"Name": "Agent", "Value": "small-talker"} in p95["Dimensions"]

    mean = next(d for d in sent if d["MetricName"] == "mean_score")
    assert {"Name": "Metric", "Value": "llm_judge"} in mean["Dimensions"]
    assert mean["Value"] == 5.0


# ---------- Lambda invoker ----------

def test_lambda_invoker_parses_payload_and_errors():
    client = MagicMock()
    client.invoke.return_value = {
        "StatusCode": 200,
        "Payload": MagicMock(read=lambda: json.dumps({"statusCode": 200, "body": {}}).encode()),
    }
    observation = LambdaInvoker("fn", client).invoke({"prompt": "你好", "category": "pun"})
    assert observation.ok and observation.status_code == 200
    sent = client.invoke.call_args.kwargs["Payload"].decode("utf-8")
    assert "你好" in sent

    client.invoke.return_value = {
        "StatusCode": 200,
        "FunctionError": "Unhandled",
        "Payload": MagicMock(read=lambda: b'{"errorMessage": "boom"}'),
    }
    observation = LambdaInvoker("fn", client).invoke({"prompt": "x", "category": "pun"})
    assert not observation.ok
    assert "Unhandled" in observation.invoke_error

    client.invoke.side_effect = RuntimeError("network down")
    observation = LambdaInvoker("fn", client).invoke({"prompt": "x", "category": "pun"})
    assert observation.invoke_error == "RuntimeError: network down"
