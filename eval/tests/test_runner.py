import json
from unittest.mock import MagicMock

import pytest

from agent_eval.invoker import LambdaInvoker
from agent_eval.reporting import publish_cloudwatch, to_markdown
from agent_eval.runner import (
    check_thresholds,
    load_config,
    load_dataset,
    run_evaluation,
)
from conftest import FakeEchoInvoker


@pytest.fixture
def config(eval_dir):
    return load_config(eval_dir / "config.yaml")


@pytest.fixture
def cases(config):
    return load_dataset(config.dataset)


# ---------- config and dataset ----------

def test_config_enables_five_metrics(config):
    assert [s.metric.name for s in config.metrics] == [
        "echo_exact_match",
        "input_preserved",
        "response_schema",
        "error_handling",
        "latency",
    ]
    assert config.function_name == "agentcore-echo-invoker"


def test_dataset_covers_success_and_error_cases(cases):
    assert len(cases) >= 20
    assert any(c.expects_error for c in cases)
    assert {"basic", "unicode", "special", "long", "error", "session"} <= {
        tag for c in cases for tag in c.tags
    }


def test_dataset_rejects_duplicate_ids(tmp_path):
    path = tmp_path / "dup.jsonl"
    line = json.dumps({"id": "x", "input": {"prompt": "a"}})
    path.write_text(f"{line}\n{line}\n")
    with pytest.raises(ValueError, match="Duplicate"):
        load_dataset(path)


# ---------- end-to-end with a fake agent ----------

def test_full_dataset_passes_against_correct_agent(config, cases):
    invoker = FakeEchoInvoker()
    report = run_evaluation(config, cases, invoker)

    assert report.passed, to_markdown(report)
    # warm-up call + one per case
    assert len(invoker.calls) == len(cases) + config.warmup_invocations


def test_broken_agent_fails_gate_with_case_details(config, cases):
    report = run_evaluation(config, cases, FakeEchoInvoker(transform=str.upper))

    assert not report.passed
    failed = {m.name for m in report.metrics if not m.passed}
    assert failed == {"echo_exact_match"}

    markdown = to_markdown(report)
    assert "❌ FAILED" in markdown
    assert "Failed cases" in markdown


def test_slow_agent_fails_latency(config, cases):
    report = run_evaluation(config, cases, FakeEchoInvoker(latency_ms=9000))
    latency = next(m for m in report.metrics if m.name == "latency")
    assert latency.failures == ["p95_ms=9000 > max 5000"]


# ---------- thresholds ----------

def test_check_thresholds():
    stats = {"pass_rate": 0.9, "p95_ms": 100.0}
    assert check_thresholds(stats, {"pass_rate": {"min": 0.8}}) == []
    assert check_thresholds(stats, {"pass_rate": {"min": 1.0}}) == ["pass_rate=0.9 < min 1"]
    assert check_thresholds(stats, {"p95_ms": {"max": 50}}) == ["p95_ms=100 > max 50"]
    assert check_thresholds(stats, {"missing": {"min": 1}}) == ["missing not available"]


# ---------- CloudWatch ----------

def test_publish_cloudwatch_sends_every_stat(config, cases):
    report = run_evaluation(config, cases, FakeEchoInvoker())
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
    assert {"Name": "Agent", "Value": "agentcore_echo_agent"} in p95["Dimensions"]


# ---------- Lambda invoker ----------

def test_lambda_invoker_parses_payload_and_errors():
    client = MagicMock()
    client.invoke.return_value = {
        "StatusCode": 200,
        "Payload": MagicMock(read=lambda: json.dumps({"statusCode": 200, "body": {}}).encode()),
    }
    observation = LambdaInvoker("fn", client).invoke({"prompt": "你好"})
    assert observation.ok and observation.status_code == 200
    sent = client.invoke.call_args.kwargs["Payload"].decode("utf-8")
    assert "你好" in sent

    client.invoke.return_value = {
        "StatusCode": 200,
        "FunctionError": "Unhandled",
        "Payload": MagicMock(read=lambda: b'{"errorMessage": "boom"}'),
    }
    observation = LambdaInvoker("fn", client).invoke({"prompt": "x"})
    assert not observation.ok
    assert "Unhandled" in observation.invoke_error

    client.invoke.side_effect = RuntimeError("network down")
    observation = LambdaInvoker("fn", client).invoke({"prompt": "x"})
    assert observation.invoke_error == "RuntimeError: network down"
