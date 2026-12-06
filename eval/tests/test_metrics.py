import pytest

from agent_eval.metrics import get_metric, registered_metrics
from agent_eval.models import Case, Observation
from conftest import FakeEchoInvoker


def ok_case(prompt="hello", **input_extra):
    return Case(id="c", input={"prompt": prompt, **input_extra})


def error_case(input_, error_type="InvalidPrompt"):
    return Case(id="e", input=input_, expect={"status_code": 400, "error_type": error_type})


FAILED_INVOKE = Observation(None, 5.0, "ReadTimeoutError: timed out")


def test_all_five_metrics_registered():
    assert set(registered_metrics()) >= {
        "echo_exact_match",
        "input_preserved",
        "response_schema",
        "error_handling",
        "latency",
    }


def test_unknown_metric_lists_registered_names():
    with pytest.raises(KeyError, match="echo_exact_match"):
        get_metric("does_not_exist")


# ---------- echo_exact_match ----------

def test_echo_exact_match_pass_and_fail():
    metric = get_metric("echo_exact_match")
    case = ok_case("你好 👋")

    assert metric.evaluate(case, FakeEchoInvoker().invoke(case.input)).passed

    broken = FakeEchoInvoker(transform=lambda p: f"echo: {p}")
    result = metric.evaluate(case, broken.invoke(case.input))
    assert not result.passed
    assert "Expected 'Echo: 你好 👋'" in result.explanation


def test_success_metrics_skip_error_cases():
    case = error_case({"prompt": ""})
    for name in ("echo_exact_match", "input_preserved", "response_schema"):
        assert not get_metric(name).applies_to(case)
    assert get_metric("error_handling").applies_to(case)
    assert get_metric("latency").applies_to(case)


@pytest.mark.parametrize(
    "name", ["echo_exact_match", "input_preserved", "response_schema", "error_handling"]
)
def test_invocation_failure_is_fail(name):
    case = error_case({}) if name == "error_handling" else ok_case()
    result = get_metric(name).evaluate(case, FAILED_INVOKE)
    assert not result.passed
    assert "Invocation failed" in result.explanation


# ---------- input_preserved ----------

def test_input_preserved_detects_mangled_input():
    case = ok_case("  padded  ")
    observation = FakeEchoInvoker().invoke(case.input)
    observation.agent_result["input"] = "padded"  # simulate stripping

    assert not get_metric("input_preserved").evaluate(case, observation).passed


# ---------- response_schema ----------

def test_response_schema_pass():
    case = ok_case()
    assert get_metric("response_schema").evaluate(case, FakeEchoInvoker().invoke(case.input)).passed


def test_response_schema_reports_missing_field_and_wrong_arch():
    case = ok_case()
    observation = FakeEchoInvoker().invoke(case.input)
    del observation.agent_result["timestamp"]
    observation.agent_result["architecture"] = "x86_64"

    result = get_metric("response_schema", {"architecture": "aarch64"}).evaluate(case, observation)

    assert not result.passed
    assert "agentResult.timestamp missing" in result.explanation
    assert "architecture='x86_64'" in result.explanation


def test_response_schema_checks_session_roundtrip():
    session = "6f1c2a9e-8b3d-4e5f-9a7b-1c2d3e4f5a6b"
    case = ok_case(sessionId=session)
    observation = FakeEchoInvoker().invoke(case.input)
    assert get_metric("response_schema").evaluate(case, observation).passed

    observation.body["sessionId"] = "other-session-id-000000000000000000"
    assert not get_metric("response_schema").evaluate(case, observation).passed


# ---------- error_handling ----------

@pytest.mark.parametrize(
    "input_, error_type",
    [
        ({}, "InvalidPrompt"),
        ({"prompt": ""}, "InvalidPrompt"),
        ({"prompt": 123}, "InvalidPrompt"),
        ({"prompt": "hi", "sessionId": "abc"}, "InvalidSessionId"),
    ],
)
def test_error_handling_pass(input_, error_type):
    case = error_case(input_, error_type)
    assert get_metric("error_handling").evaluate(case, FakeEchoInvoker().invoke(input_)).passed


def test_error_handling_fails_when_accepted():
    case = error_case({"prompt": "valid"}, "InvalidPrompt")
    result = get_metric("error_handling").evaluate(case, FakeEchoInvoker().invoke(case.input))
    assert not result.passed
    assert "expected 400 InvalidPrompt" in result.explanation


# ---------- latency ----------

def test_latency_percentiles_exclude_failures():
    metric = get_metric("latency")
    case = ok_case()
    results = [
        metric.evaluate(case, Observation({}, float(ms))) for ms in range(10, 210, 10)
    ] + [metric.evaluate(case, FAILED_INVOKE)]

    stats = metric.aggregate(results)

    assert stats["p50_ms"] == 100
    assert stats["p95_ms"] == 190
    assert stats["max_ms"] == 200
    assert stats["count"] == 21
    assert stats["pass_rate"] == pytest.approx(20 / 21)
