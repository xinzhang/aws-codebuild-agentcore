import pytest

from agent_eval import judge
from agent_eval.metrics import get_metric, registered_metrics
from agent_eval.models import Case, Observation
from conftest import FakeSmallTalkerInvoker


def ok_case(prompt="hello", category="pun", **input_extra):
    return Case(id="c", input={"prompt": prompt, "category": category, **input_extra})


def error_case(input_, error_type="InvalidPrompt"):
    return Case(id="e", input=input_, expect={"status_code": 400, "error_type": error_type})


FAILED_INVOKE = Observation(None, 5.0, "ReadTimeoutError: timed out")

SUCCESS_METRICS = (
    "llm_judge",
    "category_adherence",
    "format_check",
    "response_schema",
)


def _high_score(client, model_id, prompt):
    return '{"score": 5, "adheres": true, "reason": "fits the category"}'


@pytest.fixture
def high_judge(monkeypatch):
    judge.clear()
    monkeypatch.setattr("agent_eval.judge.converse", _high_score)
    yield
    judge.clear()


def test_metrics_registered():
    assert set(registered_metrics()) >= {
        "llm_judge",
        "category_adherence",
        "format_check",
        "response_schema",
        "error_handling",
        "latency",
    }
    assert "echo_exact_match" not in registered_metrics()
    assert "input_preserved" not in registered_metrics()


def test_unknown_metric_lists_registered_names():
    with pytest.raises(KeyError, match="llm_judge"):
        get_metric("does_not_exist")


def test_success_metrics_skip_error_cases():
    case = error_case({"prompt": ""})
    for name in SUCCESS_METRICS:
        assert not get_metric(name).applies_to(case)
    assert get_metric("error_handling").applies_to(case)
    assert get_metric("latency").applies_to(case)


@pytest.mark.parametrize("name", list(SUCCESS_METRICS) + ["error_handling"])
def test_invocation_failure_is_fail(name):
    case = error_case({}) if name == "error_handling" else ok_case()
    result = get_metric(name).evaluate(case, FAILED_INVOKE)
    assert not result.passed
    assert "Invocation failed" in result.explanation


# ---------- judge ----------

def test_llm_judge_passes_at_threshold(high_judge):
    case = ok_case("a coffee machine", "pun")
    result = get_metric("llm_judge").evaluate(case, FakeSmallTalkerInvoker().invoke(case.input))
    assert result.passed
    assert result.value == 5


def test_llm_judge_fails_below_threshold(monkeypatch):
    judge.clear()
    monkeypatch.setattr(
        "agent_eval.judge.converse",
        lambda client, model_id, prompt: '{"score": 2, "adheres": true, "reason": "flat"}',
    )
    case = ok_case()
    result = get_metric("llm_judge", {"pass_threshold": 3}).evaluate(
        case, FakeSmallTalkerInvoker().invoke(case.input)
    )
    assert not result.passed
    assert result.value == 2
    assert "flat" in result.explanation


def test_llm_judge_threshold_override_can_pass_a_low_score(monkeypatch):
    judge.clear()
    monkeypatch.setattr(
        "agent_eval.judge.converse",
        lambda client, model_id, prompt: '{"score": 2, "adheres": true, "reason": "mild"}',
    )
    case = ok_case()
    result = get_metric("llm_judge", {"pass_threshold": 2}).evaluate(
        case, FakeSmallTalkerInvoker().invoke(case.input)
    )
    assert result.passed


def test_category_adherence_fails_when_judge_says_no(monkeypatch):
    judge.clear()
    monkeypatch.setattr(
        "agent_eval.judge.converse",
        lambda client, model_id, prompt: '{"score": 5, "adheres": false, "reason": "this is a weather report"}',
    )
    case = ok_case(category="pun")
    observation = FakeSmallTalkerInvoker().invoke(case.input)

    adherence = get_metric("category_adherence").evaluate(case, observation)
    score = get_metric("llm_judge").evaluate(case, observation)

    assert not adherence.passed
    assert "weather" in adherence.explanation
    assert score.passed


def test_judge_is_called_once_for_both_metrics(monkeypatch):
    judge.clear()
    calls = []

    def fake(client, model_id, prompt):
        calls.append(prompt)
        return '{"score": 4, "adheres": true, "reason": "ok"}'

    monkeypatch.setattr("agent_eval.judge.converse", fake)
    case = ok_case(category="networking")
    observation = FakeSmallTalkerInvoker().invoke(case.input)
    get_metric("llm_judge").evaluate(case, observation)
    get_metric("category_adherence").evaluate(case, observation)
    assert len(calls) == 1


def test_throttled_judge_is_retried(monkeypatch):

    judge.clear()
    calls = {"n": 0}

    def flaky(client, model_id, prompt):
        calls["n"] += 1
        if calls["n"] < 3:
            raise RuntimeError("ThrottlingException: Too many requests")
        return '{"score": 4, "adheres": true, "reason": "recovered"}'

    monkeypatch.setattr("agent_eval.judge.converse", flaky)
    monkeypatch.setattr("agent_eval.judge.time.sleep", lambda seconds: None)

    case = ok_case()
    result = get_metric("llm_judge").evaluate(case, FakeSmallTalkerInvoker().invoke(case.input))

    assert result.passed
    assert result.value == 4
    assert calls["n"] == 3


def test_judge_transport_failure_does_not_score_zero(monkeypatch):

    judge.clear()
    monkeypatch.setattr(
        "agent_eval.judge.converse",
        lambda client, model_id, prompt: (_ for _ in ()).throw(RuntimeError("ThrottlingException")),
    )
    monkeypatch.setattr("agent_eval.judge.time.sleep", lambda seconds: None)

    case = ok_case()
    result = get_metric("llm_judge").evaluate(case, FakeSmallTalkerInvoker().invoke(case.input))

    assert not result.passed
    assert result.value is None


def test_unparseable_judge_output_fails(monkeypatch):
    judge.clear()
    monkeypatch.setattr(
        "agent_eval.judge.converse",
        lambda client, model_id, prompt: "I give it a four.",
    )
    case = ok_case()
    result = get_metric("llm_judge").evaluate(case, FakeSmallTalkerInvoker().invoke(case.input))
    assert not result.passed
    assert "Judge failed" in result.explanation


# ---------- format ----------

def test_format_joke_is_one_line():
    case = ok_case(category="tech")
    assert get_metric("format_check").evaluate(
        case, FakeSmallTalkerInvoker().invoke(case.input)
    ).passed


def test_format_joke_rejects_extra_lines():
    case = ok_case(category="tech")
    result = get_metric("format_check").evaluate(
        case, FakeSmallTalkerInvoker(extra_lines=1).invoke(case.input)
    )
    assert not result.passed
    assert "2 content" in result.explanation


def test_format_ice_breaker_allows_two_lines():
    case = ok_case(category="first-day")
    assert get_metric("format_check").evaluate(
        case, FakeSmallTalkerInvoker().invoke(case.input)
    ).passed


def test_format_ice_breaker_rejects_three_lines():
    case = ok_case(category="first-day")
    result = get_metric("format_check").evaluate(
        case, FakeSmallTalkerInvoker(extra_lines=2).invoke(case.input)
    )
    assert not result.passed


# ---------- response_schema ----------

def test_response_schema_pass():
    case = ok_case()
    assert get_metric("response_schema").evaluate(
        case, FakeSmallTalkerInvoker().invoke(case.input)
    ).passed


def test_response_schema_reports_missing_field_and_wrong_arch():
    case = ok_case()
    observation = FakeSmallTalkerInvoker().invoke(case.input)
    del observation.agent_result["timestamp"]
    observation.agent_result["architecture"] = "x86_64"

    result = get_metric("response_schema", {"architecture": "aarch64"}).evaluate(case, observation)

    assert not result.passed
    assert "agentResult.timestamp missing" in result.explanation
    assert "architecture='x86_64'" in result.explanation


def test_response_schema_checks_session_roundtrip():
    session = "6f1c2a9e-8b3d-4e5f-9a7b-1c2d3e4f5a6b"
    case = ok_case(sessionId=session)
    observation = FakeSmallTalkerInvoker().invoke(case.input)
    assert get_metric("response_schema").evaluate(case, observation).passed

    observation.body["sessionId"] = "other-session-id-000000000000000000"
    assert not get_metric("response_schema").evaluate(case, observation).passed


def test_response_schema_checks_kind_matches_category():
    case = ok_case(category="meeting-opener")
    observation = FakeSmallTalkerInvoker().invoke(case.input)
    observation.agent_result["kind"] = "joke"
    result = get_metric("response_schema").evaluate(case, observation)
    assert not result.passed
    assert "ice-breaker" in result.explanation


# ---------- error_handling ----------

@pytest.mark.parametrize(
    "input_, error_type",
    [
        ({}, "InvalidPrompt"),
        ({"prompt": ""}, "InvalidPrompt"),
        ({"prompt": 123, "category": "pun"}, "InvalidPrompt"),
        ({"prompt": "hi", "category": "pun", "sessionId": "abc"}, "InvalidSessionId"),
        ({"prompt": "hi"}, "InvalidCategory"),
        ({"prompt": "hi", "category": "limerick"}, "InvalidCategory"),
    ],
)
def test_error_handling_pass(input_, error_type):
    case = error_case(input_, error_type)
    assert get_metric("error_handling").evaluate(
        case, FakeSmallTalkerInvoker().invoke(input_)
    ).passed


def test_error_handling_fails_when_accepted():
    case = error_case({"prompt": "valid", "category": "pun"}, "InvalidPrompt")
    result = get_metric("error_handling").evaluate(
        case, FakeSmallTalkerInvoker().invoke(case.input)
    )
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
