
import io
import json

from unittest.mock import patch
from uuid import uuid4

import boto3
import pytest

from botocore.response import StreamingBody
from botocore.stub import Stubber

import handler as app


TEST_RUNTIME_ARN = (
    "arn:aws:bedrock-agentcore:"
    "ap-southeast-2:123456789012:"
    "runtime/echo_agent-AbCdEf1234"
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
):

    return {
        "agentRuntimeArn": TEST_RUNTIME_ARN,
        "runtimeSessionId": session_id,
        "qualifier": "DEFAULT",
        "contentType": "application/json",
        "accept": "application/json",
        "payload": json.dumps(
            {"prompt": prompt},
            ensure_ascii=False,
        ).encode("utf-8"),
    }


# ----------------------------------------
# Test 1: Successful invocation
# ----------------------------------------

def test_successful_invocation():

    client = create_test_client()

    agent_result = {
        "status": "success",
        "version": "1.0.0",
        "response": "Echo: Hello AgentCore",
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
                    "response": "Echo: New session",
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
                {"prompt": "New session"},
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
# Test 5: Missing runtime ARN
# ----------------------------------------

def test_missing_runtime_arn(monkeypatch):

    monkeypatch.delenv(
        "AGENT_RUNTIME_ARN",
        raising=False,
    )

    result = app.handler(
        {"prompt": "Hello"},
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
                "sessionId": TEST_SESSION_ID,
            },
            None,
        )

    assert result["statusCode"] == 504

    assert (
        result["body"]["errorType"]
        == "AgentCoreTimeout"
    )
