
import io
import json
import re

from unittest.mock import patch
from uuid import uuid4

import boto3
import pytest

from botocore.response import StreamingBody
from botocore.stub import ANY, Stubber

import handler as app


TEST_RUNTIME_ARN = (
    "arn:aws:bedrock-agentcore:"
    "ap-southeast-2:123456789012:"
    "runtime/small_talker-AbCdEf1234"
)

TEST_SESSION_ID = (
    "550e8400-e29b-41d4-a716-446655440000"
)


# ----------------------------------------
# Test configuration
# ----------------------------------------

@pytest.fixture(autouse=True)
def configure_environment(monkeypatch):

    monkeypatch.setenv(
        "AGENT_RUNTIME_ARN",
        TEST_RUNTIME_ARN,
    )

    monkeypatch.setenv(
        "AGENT_RUNTIME_QUALIFIER",
        "DEFAULT",
    )

    monkeypatch.setenv(
        "AWS_REGION",
        "ap-southeast-2",
    )

    app.get_agentcore_client.cache_clear()

    yield

    app.get_agentcore_client.cache_clear()


# ----------------------------------------
# Helpers
# ----------------------------------------

def create_test_client():

    return boto3.client(
        "bedrock-agentcore",
        region_name="ap-southeast-2",
        aws_access_key_id="testing",
        aws_secret_access_key="testing",
    )


def create_stream(data: dict):

    raw = json.dumps(data).encode("utf-8")

    return StreamingBody(
        io.BytesIO(raw),
        len(raw),
    )


def expected_params(
    prompt: str,
    session_id: str,
    category: str = "pun",
):

    return {
        "agentRuntimeArn": TEST_RUNTIME_ARN,
        "runtimeSessionId": session_id,
        "qualifier": "DEFAULT",
        "contentType": "application/json",
        "accept": "application/json",
        "payload": json.dumps(
            {"prompt": prompt, "category": category},
            ensure_ascii=False,
        ).encode("utf-8"),
        "traceParent": ANY,
        "traceId": ANY,
    }


# ----------------------------------------
# Test 1: Successful invocation
# ----------------------------------------

def test_successful_invocation():

    client = create_test_client()

    agent_result = {
        "status": "success",
        "version": "1.0.0",
        "response": "Why did the deploy cross the road?",
    }

    with Stubber(client) as stubber:

        stubber.add_response(
            "invoke_agent_runtime",
            {
                "runtimeSessionId": TEST_SESSION_ID,
                "contentType": "application/json",
                "statusCode": 200,
                "response": create_stream(
                    agent_result
                ),
            },
            expected_params(
                "Hello AgentCore",
                TEST_SESSION_ID,
            ),
        )

        with patch.object(
            app,
            "get_agentcore_client",
            return_value=client,
        ):

            result = app.handler(
                {
                    "prompt": "Hello AgentCore",
                    "category": "pun",
                    "sessionId": TEST_SESSION_ID,
                },
                None,
            )

        stubber.assert_no_pending_responses()

    assert result["statusCode"] == 200

    assert (
        result["body"]["sessionId"]
        == TEST_SESSION_ID
    )

    assert (
        result["body"]["agentResult"]
        == agent_result
    )


# ----------------------------------------
# Test 2: Generate a new session
# ----------------------------------------

def test_generate_session_id():

    client = create_test_client()

    generated_id = uuid4()

    with Stubber(client) as stubber:

        stubber.add_response(
            "invoke_agent_runtime",
            {
                "runtimeSessionId": str(generated_id),
                "contentType": "application/json",
                "statusCode": 200,
                "response": create_stream({
                    "response": "New session joke",
                }),
            },
            expected_params(
                "New session",
                str(generated_id),
            ),
        )

        with (
            patch.object(
                app,
                "uuid4",
                return_value=generated_id,
            ),
            patch.object(
                app,
                "get_agentcore_client",
                return_value=client,
            ),
        ):

            result = app.handler(
                {"prompt": "New session", "category": "pun"},
                None,
            )

        stubber.assert_no_pending_responses()

    assert result["statusCode"] == 200

    assert (
        result["body"]["sessionId"]
        == str(generated_id)
    )


# ----------------------------------------
# Test 3: Invalid prompt
# ----------------------------------------

@pytest.mark.parametrize(
    "event",
    [
        {},
        {"prompt": ""},
        {"prompt": "   "},
        {"prompt": 123},
    ],
)
def test_invalid_prompt(event):

    with patch.object(
        app,
        "get_agentcore_client",
    ) as mock_client:

        result = app.handler(
            event,
            None,
        )

        mock_client.assert_not_called()

    assert result["statusCode"] == 400

    assert (
        result["body"]["errorType"]
        == "InvalidPrompt"
    )


# ----------------------------------------
# Test 4: Invalid session ID
# ----------------------------------------

def test_invalid_session_id():

    result = app.handler(
        {
            "prompt": "Hello",
            "sessionId": "abc",
        },
        None,
    )

    assert result["statusCode"] == 400

    assert (
        result["body"]["errorType"]
        == "InvalidSessionId"
    )


# ----------------------------------------
# Test 4b: Invalid category
# ----------------------------------------

@pytest.mark.parametrize(
    "event",
    [
        {"prompt": "Hello"},
        {"prompt": "Hello", "category": ""},
        {"prompt": "Hello", "category": "   "},
        {"prompt": "Hello", "category": "limerick"},
        {"prompt": "Hello", "category": 5},
    ],
)
def test_invalid_category(event):

    with patch.object(
        app,
        "get_agentcore_client",
    ) as mock_client:

        result = app.handler(
            event,
            None,
        )

        mock_client.assert_not_called()

    assert result["statusCode"] == 400

    assert (
        result["body"]["errorType"]
        == "InvalidCategory"
    )


# ----------------------------------------
# Test 5: Missing runtime ARN
# ----------------------------------------

def test_missing_runtime_arn(monkeypatch):

    monkeypatch.delenv(
        "AGENT_RUNTIME_ARN",
        raising=False,
    )

    result = app.handler(
        {"prompt": "Hello", "category": "pun"},
        None,
    )

    assert result["statusCode"] == 500

    assert (
        result["body"]["errorType"]
        == "ConfigurationError"
    )


# ----------------------------------------
# Test 6: AWS access denied
# ----------------------------------------

def test_access_denied():

    client = create_test_client()

    with Stubber(client) as stubber:

        stubber.add_client_error(
            "invoke_agent_runtime",
            service_error_code="AccessDeniedException",
            service_message="Access denied",
            http_status_code=403,
            expected_params=expected_params(
                "Hello",
                TEST_SESSION_ID,
            ),
        )

        with patch.object(
            app,
            "get_agentcore_client",
            return_value=client,
        ):

            result = app.handler(
                {
                    "prompt": "Hello",
                    "category": "pun",
                    "sessionId": TEST_SESSION_ID,
                },
                None,
            )

        stubber.assert_no_pending_responses()

    assert result["statusCode"] == 403

    assert (
        result["body"]["errorType"]
        == "AccessDeniedException"
    )


# ----------------------------------------
# Test 7: Invalid JSON response
# ----------------------------------------

def test_invalid_json_response():

    client = create_test_client()

    raw = b"not valid JSON"

    with Stubber(client) as stubber:

        stubber.add_response(
            "invoke_agent_runtime",
            {
                "runtimeSessionId": TEST_SESSION_ID,
                "contentType": "application/json",
                "statusCode": 200,
                "response": StreamingBody(
                    io.BytesIO(raw),
                    len(raw),
                ),
            },
            expected_params(
                "Hello",
                TEST_SESSION_ID,
                "tech",
            ),
        )

        with patch.object(
            app,
            "get_agentcore_client",
            return_value=client,
        ):

            result = app.handler(
                {
                    "prompt": "Hello",
                    "category": "tech",
                    "sessionId": TEST_SESSION_ID,
                },
                None,
            )

    assert result["statusCode"] == 502

    assert (
        result["body"]["errorType"]
        == "InvalidAgentResponse"
    )


# ----------------------------------------
# Test 8: AgentCore timeout
# ----------------------------------------

def test_agentcore_timeout():

    from botocore.exceptions import ReadTimeoutError

    with patch.object(
        app,
        "get_agentcore_client",
    ) as mock_client:

        mock_client.return_value \
            .invoke_agent_runtime.side_effect = (
                ReadTimeoutError(
                    endpoint_url="https://example.test"
                )
            )

        result = app.handler(
            {
                "prompt": "Hello",
                "category": "dad",
                "sessionId": TEST_SESSION_ID,
            },
            None,
        )

    assert result["statusCode"] == 504

    assert (
        result["body"]["errorType"]
        == "AgentCoreTimeout"
    )


# ----------------------------------------
# Test 9: trace headers for AgentCore Observability
# ----------------------------------------

TRACEPARENT = re.compile(r"00-([0-9a-f]{32})-([0-9a-f]{16})-(00|01)")
XRAY = re.compile(r"Root=1-([0-9a-f]{8})-([0-9a-f]{24});Parent=([0-9a-f]{16});Sampled=([01])")


def test_trace_headers_sampled_and_consistent(monkeypatch):

    monkeypatch.delenv("TRACE_SAMPLE_RATE", raising=False)

    traceparent, xray = app.build_trace_headers()

    tp = TRACEPARENT.fullmatch(traceparent)
    xr = XRAY.fullmatch(xray)

    assert tp and xr

    # Same trace id, same parent span, same sampling decision
    assert tp.group(1) == xr.group(1) + xr.group(2)
    assert tp.group(2) == xr.group(3)
    assert tp.group(3) == "01" and xr.group(4) == "1"


def test_trace_headers_not_sampled_at_zero_rate(monkeypatch):

    monkeypatch.setenv("TRACE_SAMPLE_RATE", "0")

    traceparent, xray = app.build_trace_headers()

    assert traceparent.endswith("-00")
    assert xray.endswith("Sampled=0")


def test_trace_ids_are_unique():

    ids = {app.build_trace_headers()[0] for _ in range(50)}

    assert len(ids) == 50


class _StopBeforeSend(Exception):
    pass


def test_explicit_xray_header_overrides_lambda_environment(monkeypatch):
    """Inside Lambda, botocore adds the function's own (unsampled)
    X-Amzn-Trace-Id when none is set. Ours must be the one sent."""

    lambda_header = (
        "Root=1-00000000-000000000000000000000000;"
        "Parent=0000000000000000;Sampled=0"
    )
    monkeypatch.setenv("_X_AMZN_TRACE_ID", lambda_header)
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "agentcore-small-talker-invoker")
    monkeypatch.delenv("TRACE_SAMPLE_RATE", raising=False)

    client = create_test_client()
    sent = {}

    def capture(request, **kwargs):
        sent.update({k: v.decode() if isinstance(v, bytes) else v for k, v in request.headers.items()})
        raise _StopBeforeSend()

    client.meta.events.register_last("before-send.bedrock-agentcore.*", capture)

    with patch.object(app, "get_agentcore_client", return_value=client):
        with pytest.raises(_StopBeforeSend):
            app.handler(
                {"prompt": "Hi", "category": "pun", "sessionId": TEST_SESSION_ID},
                None,
            )

    assert sent["X-Amzn-Trace-Id"] != lambda_header
    assert sent["X-Amzn-Trace-Id"].endswith("Sampled=1")
    assert sent["traceparent"].endswith("-01")


def test_botocore_adds_lambda_header_without_explicit_trace_id(monkeypatch):
    """Documents the root cause: without traceId, botocore sends the
    Lambda environment's unsampled header."""

    lambda_header = (
        "Root=1-00000000-000000000000000000000000;"
        "Parent=0000000000000000;Sampled=0"
    )
    monkeypatch.setenv("_X_AMZN_TRACE_ID", lambda_header)
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "agentcore-small-talker-invoker")

    client = create_test_client()
    sent = {}

    def capture(request, **kwargs):
        sent.update({k: v.decode() if isinstance(v, bytes) else v for k, v in request.headers.items()})
        raise _StopBeforeSend()

    client.meta.events.register_last("before-send.bedrock-agentcore.*", capture)

    with pytest.raises(_StopBeforeSend):
        client.invoke_agent_runtime(
            agentRuntimeArn=TEST_RUNTIME_ARN,
            runtimeSessionId=TEST_SESSION_ID,
            payload=b"{}",
        )

    assert sent["X-Amzn-Trace-Id"] == lambda_header
