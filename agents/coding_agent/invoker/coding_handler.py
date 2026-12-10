"""Invoke the coding-agent runtime. Validate the event, then call AgentCore."""

from __future__ import annotations

import json
import logging
import os
import random
import re
import secrets
import time
from collections.abc import Mapping
from contextlib import closing
from functools import lru_cache
from typing import Any
from uuid import uuid4

import boto3
from botocore.config import Config
from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    ConnectTimeoutError,
    ReadTimeoutError,
)

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

MAX_RESPONSE_BYTES = 2 * 1024 * 1024

# Keep in sync with agents/coding_agent/request.py.
TASK_ID_PATTERN = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}\Z")
SNAPSHOT_URI_PATTERN = re.compile(
    r"s3://[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]/[A-Za-z0-9._~/-]+\.(?:zip|tar\.gz|tgz)\Z"
)
SESSION_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{32,99}")

# Under the function timeout (900s) and above CLAUDE_TIMEOUT_SECONDS (600).
READ_TIMEOUT_SECONDS = 840


@lru_cache(maxsize=1)
def get_agentcore_client() -> Any:
    return boto3.client(
        "bedrock-agentcore",
        region_name=os.environ.get("AWS_REGION", "ap-southeast-2"),
        config=Config(
            connect_timeout=5,
            read_timeout=READ_TIMEOUT_SECONDS,
            retries={"mode": "standard", "total_max_attempts": 1},
        ),
    )


def new_session_id() -> str:
    return str(uuid4())


def build_trace_headers() -> tuple[str, str]:
    """Return (traceparent, X-Amzn-Trace-Id) for one AgentCore call.

    AgentCore takes the sampling decision from the caller, and the X-Ray
    header wins over traceparent. Inside Lambda, botocore would otherwise
    send the function's own unsampled header. TRACE_SAMPLE_RATE (0.0-1.0,
    default 1.0) is the fraction of calls whose traces are exported.
    """

    try:
        rate = float(os.environ.get("TRACE_SAMPLE_RATE", "1.0"))
    except ValueError:
        rate = 1.0

    sampled = random.random() < rate
    epoch = f"{int(time.time()):08x}"
    unique = secrets.token_hex(12)
    parent = secrets.token_hex(8)
    traceparent = f"00-{epoch}{unique}-{parent}-{'01' if sampled else '00'}"
    xray = f"Root=1-{epoch}-{unique};Parent={parent};Sampled={1 if sampled else 0}"
    return traceparent, xray


def handler(event: object, context: object) -> dict[str, Any]:
    if not isinstance(event, dict):
        return _error(400, "Event must be a JSON object", "InvalidRequest")

    prompt = event.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        return _error(400, "prompt must be a non-empty string", "InvalidPrompt")

    task_error = _task_error(event)
    if task_error is not None:
        return task_error

    session_id, session_error = _session_id(event)
    if session_error is not None:
        return session_error
    assert session_id is not None

    runtime_arn = os.environ.get("AGENT_RUNTIME_ARN")
    qualifier = os.environ.get("AGENT_RUNTIME_QUALIFIER", "DEFAULT")
    if not runtime_arn:
        logger.error("AGENT_RUNTIME_ARN is not configured")
        return _error(
            500,
            "Agent runtime is not configured",
            "ConfigurationError",
            session_id,
        )

    payload = _payload(prompt.strip(), event)
    request_id = getattr(context, "aws_request_id", "local")
    logger.info(
        "Invoking coding agent: request_id=%s qualifier=%s",
        request_id,
        qualifier,
    )

    try:
        return _invoke(runtime_arn, qualifier, session_id, payload, request_id)
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "UnknownError")
        logger.warning(
            "AgentCore service error: code=%s request_id=%s",
            code,
            request_id,
        )
        status_map = {
            "AccessDeniedException": 403,
            "ValidationException": 400,
            "ResourceNotFoundException": 404,
            "ThrottlingException": 429,
            "RuntimeClientError": 502,
            "InternalServerException": 502,
            "RuntimeUnavailableException": 503,
            "ServiceUnavailableException": 503,
            "RuntimeTimeoutException": 504,
        }
        return _error(
            status_map.get(code, 502),
            "AgentCore invocation failed",
            code,
            session_id,
        )
    except (ConnectTimeoutError, ReadTimeoutError):
        logger.warning("AgentCore request timed out: request_id=%s", request_id)
        return _error(504, "Agent runtime request timed out", "AgentCoreTimeout", session_id)
    except (json.JSONDecodeError, UnicodeDecodeError, KeyError):
        logger.warning("Invalid AgentCore response: request_id=%s", request_id)
        return _error(
            502,
            "Agent runtime returned an invalid response",
            "InvalidAgentResponse",
            session_id,
        )
    except BotoCoreError as exc:
        logger.warning(
            "AWS SDK error: type=%s request_id=%s",
            type(exc).__name__,
            request_id,
        )
        return _error(
            502,
            "Unable to communicate with AgentCore",
            "AgentCoreSDKError",
            session_id,
        )


def _task_error(event: Mapping[str, Any]) -> dict[str, Any] | None:
    task_id = event.get("task_id")
    snapshot = event.get("snapshot_s3_uri")
    if (task_id is None) == (snapshot is None):
        return _error(
            400,
            "provide exactly one of task_id or snapshot_s3_uri",
            "InvalidTask",
        )
    if task_id is not None and (
        not isinstance(task_id, str) or not TASK_ID_PATTERN.fullmatch(task_id)
    ):
        return _error(400, "task_id must be a short lowercase id", "InvalidTask")
    if snapshot is not None and (
        not isinstance(snapshot, str) or not SNAPSHOT_URI_PATTERN.fullmatch(snapshot)
    ):
        return _error(
            400,
            "snapshot_s3_uri must be s3://bucket/key ending in .zip, .tar.gz, or .tgz",
            "InvalidTask",
        )
    return None


def _session_id(event: Mapping[str, Any]) -> tuple[str | None, dict[str, Any] | None]:
    session_id = event.get("sessionId")
    if session_id is None:
        return new_session_id(), None
    if not isinstance(session_id, str) or not SESSION_ID_PATTERN.fullmatch(session_id):
        return None, _error(400, "Invalid sessionId", "InvalidSessionId")
    return session_id, None


def _payload(prompt: str, event: Mapping[str, Any]) -> bytes:
    body: dict[str, str] = {"prompt": prompt}
    task_id = event.get("task_id")
    snapshot = event.get("snapshot_s3_uri")
    if isinstance(task_id, str):
        body["task_id"] = task_id
    if isinstance(snapshot, str):
        body["snapshot_s3_uri"] = snapshot
    return json.dumps(body, ensure_ascii=False).encode("utf-8")


def _invoke(
    runtime_arn: str,
    qualifier: str,
    session_id: str,
    payload: bytes,
    request_id: str,
) -> dict[str, Any]:
    client = get_agentcore_client()
    traceparent, xray_trace_id = build_trace_headers()
    response = client.invoke_agent_runtime(
        agentRuntimeArn=runtime_arn,
        runtimeSessionId=session_id,
        qualifier=qualifier,
        contentType="application/json",
        accept="application/json",
        payload=payload,
        traceParent=traceparent,
        traceId=xray_trace_id,
    )
    status_code = response.get("statusCode", 200)
    returned_session = response.get("runtimeSessionId", session_id)
    content_type = response.get("contentType", "")

    with closing(response["response"]) as stream:
        if not 200 <= status_code < 300:
            logger.warning("AgentCore returned status=%s", status_code)
            return _error(
                502,
                "Agent runtime returned an error",
                "RuntimeResponseError",
                session_id,
            )
        if content_type.split(";")[0].strip().lower() != "application/json":
            return _error(
                502,
                "Unsupported agent response format",
                "UnsupportedContentType",
                session_id,
            )
        raw = stream.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            return _error(
                502,
                "Agent response exceeds size limit",
                "ResponseTooLarge",
                session_id,
            )

    agent_result = json.loads(raw.decode("utf-8"))
    logger.info("AgentCore invocation completed: request_id=%s", request_id)
    return {
        "statusCode": 200,
        "body": {
            "status": "success",
            "sessionId": returned_session,
            "qualifier": qualifier,
            "agentResult": agent_result,
        },
    }


def _error(
    status_code: int,
    message: str,
    error_type: str,
    session_id: str | None = None,
) -> dict[str, Any]:
    return {
        "statusCode": status_code,
        "body": {
            "status": "error",
            "errorType": error_type,
            "message": message,
            "sessionId": session_id,
        },
    }
