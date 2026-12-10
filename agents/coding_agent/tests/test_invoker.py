import io
import json
from unittest.mock import patch
from uuid import uuid4

import boto3
import pytest
from botocore.response import StreamingBody
from botocore.stub import ANY, Stubber

import coding_handler as app

TEST_RUNTIME_ARN = (
    "arn:aws:bedrock-agentcore:ap-southeast-2:123456789012:runtime/coding_agent-example"
)
TEST_SESSION_ID = "550e8400-e29b-41d4-a716-446655440000"


@pytest.fixture(autouse=True)
def configure_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_RUNTIME_ARN", TEST_RUNTIME_ARN)
    monkeypatch.setenv("AGENT_RUNTIME_QUALIFIER", "DEFAULT")
    monkeypatch.setenv("AWS_REGION", "ap-southeast-2")
    app.get_agentcore_client.cache_clear()
    yield
    app.get_agentcore_client.cache_clear()


def test_missing_prompt_does_not_call_runtime() -> None:
    with patch.object(app, "get_agentcore_client", side_effect=AssertionError("called")):
        result = app.handler({"task_id": "add_two"}, None)
    assert result["statusCode"] == 400
    assert result["body"]["errorType"] == "InvalidPrompt"


def test_requires_one_task_source() -> None:
    result = app.handler({"prompt": "do it"}, None)
    assert result["body"]["errorType"] == "InvalidTask"

    result = app.handler(
        {
            "prompt": "do it",
            "task_id": "add_two",
            "snapshot_s3_uri": "s3://bucket/snap.zip",
        },
        None,
    )
    assert result["body"]["errorType"] == "InvalidTask"


def test_invokes_runtime_with_task_and_trace_headers() -> None:
    client = boto3.client(
        "bedrock-agentcore",
        region_name="ap-southeast-2",
        aws_access_key_id="testing",
        aws_secret_access_key="testing",
    )
    agent_result = {"status": "success", "diff": "", "exit_code": 0}
    with Stubber(client) as stubber:
        stubber.add_response(
            "invoke_agent_runtime",
            {
                "runtimeSessionId": TEST_SESSION_ID,
                "contentType": "application/json",
                "statusCode": 200,
                "response": _stream(agent_result),
            },
            {
                "agentRuntimeArn": TEST_RUNTIME_ARN,
                "runtimeSessionId": TEST_SESSION_ID,
                "qualifier": "DEFAULT",
                "contentType": "application/json",
                "accept": "application/json",
                "payload": json.dumps(
                    {"prompt": "Implement add", "task_id": "add_two"},
                    ensure_ascii=False,
                ).encode("utf-8"),
                "traceParent": ANY,
                "traceId": ANY,
            },
        )
        with patch.object(app, "get_agentcore_client", return_value=client):
            result = app.handler(
                {
                    "prompt": "Implement add",
                    "task_id": "add_two",
                    "sessionId": TEST_SESSION_ID,
                },
                None,
            )
        stubber.assert_no_pending_responses()

    assert result["statusCode"] == 200
    assert result["body"]["agentResult"] == agent_result
    assert result["body"]["sessionId"] == TEST_SESSION_ID


def test_generates_a_session_id() -> None:
    client = boto3.client(
        "bedrock-agentcore",
        region_name="ap-southeast-2",
        aws_access_key_id="testing",
        aws_secret_access_key="testing",
    )
    generated = uuid4()
    with Stubber(client) as stubber:
        stubber.add_response(
            "invoke_agent_runtime",
            {
                "runtimeSessionId": str(generated),
                "contentType": "application/json",
                "statusCode": 200,
                "response": _stream({"status": "success"}),
            },
            {
                "agentRuntimeArn": TEST_RUNTIME_ARN,
                "runtimeSessionId": str(generated),
                "qualifier": "DEFAULT",
                "contentType": "application/json",
                "accept": "application/json",
                "payload": ANY,
                "traceParent": ANY,
                "traceId": ANY,
            },
        )
        with (
            patch.object(app, "new_session_id", return_value=str(generated)),
            patch.object(app, "get_agentcore_client", return_value=client),
        ):
            result = app.handler(
                {"prompt": "Implement add", "task_id": "add_two"},
                None,
            )
        stubber.assert_no_pending_responses()
    assert result["body"]["sessionId"] == str(generated)


def _stream(data: dict[str, object]) -> StreamingBody:
    raw = json.dumps(data).encode("utf-8")
    return StreamingBody(io.BytesIO(raw), len(raw))
