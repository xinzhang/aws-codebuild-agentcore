
import json
import logging
import os
import re

from contextlib import closing
from functools import lru_cache
from uuid import uuid4

import boto3

from botocore.config import Config
from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    ConnectTimeoutError,
    ReadTimeoutError,
)


# ----------------------------------------
# Logging and configuration
# ----------------------------------------

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

MAX_RESPONSE_BYTES = 2 * 1024 * 1024

SESSION_ID_PATTERN = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9_-]{32,99}"
)


# ----------------------------------------
# Create and reuse AgentCore client
# ----------------------------------------

@lru_cache(maxsize=1)
def get_agentcore_client():

    return boto3.client(
        "bedrock-agentcore",

        region_name=os.environ.get(
            "AWS_REGION",
            "ap-southeast-2",
        ),

        config=Config(
            connect_timeout=5,
            read_timeout=90,

            retries={
                "mode": "standard",
                "total_max_attempts": 1,
            },
        ),
    )


# ----------------------------------------
# Standard error response
# ----------------------------------------

def error_response(
    status_code: int,
    message: str,
    *,
    error_type: str,
    session_id: str | None = None,
) -> dict:

    return {
        "statusCode": status_code,
        "body": {
            "status": "error",
            "errorType": error_type,
            "message": message,
            "sessionId": session_id,
        },
    }


# ----------------------------------------
# Lambda entrypoint
# ----------------------------------------

def handler(event: dict, context) -> dict:

    session_id = None

    # Validate Lambda event

    if not isinstance(event, dict):

        return error_response(
            400,
            "Event must be a JSON object",
            error_type="InvalidRequest",
        )

    prompt = event.get("prompt")

    if not isinstance(prompt, str) or not prompt.strip():

        return error_response(
            400,
            "prompt must be a non-empty string",
            error_type="InvalidPrompt",
        )

    # Create or reuse runtime session

    session_id = event.get("sessionId")

    if session_id is None:

        session_id = str(uuid4())

    elif (
        not isinstance(session_id, str)
        or not SESSION_ID_PATTERN.fullmatch(session_id)
    ):

        return error_response(
            400,
            "Invalid sessionId",
            error_type="InvalidSessionId",
        )

    # Read deployment configuration

    runtime_arn = os.environ.get(
        "AGENT_RUNTIME_ARN"
    )

    qualifier = os.environ.get(
        "AGENT_RUNTIME_QUALIFIER",
        "DEFAULT",
    )

    if not runtime_arn:

        logger.error(
            "AGENT_RUNTIME_ARN is not configured"
        )

        return error_response(
            500,
            "Agent runtime is not configured",
            error_type="ConfigurationError",
            session_id=session_id,
        )

    # Prepare AgentCore request

    payload = json.dumps(
        {
            "prompt": prompt,
        },
        ensure_ascii=False,
    ).encode("utf-8")

    request_id = getattr(
        context,
        "aws_request_id",
        "local",
    )

    logger.info(
        "Invoking AgentCore: request_id=%s qualifier=%s",
        request_id,
        qualifier,
    )

    try:

        client = get_agentcore_client()

        # --------------------------------
        # Invoke AgentCore Runtime
        # --------------------------------

        response = client.invoke_agent_runtime(
            agentRuntimeArn=runtime_arn,

            runtimeSessionId=session_id,

            qualifier=qualifier,

            contentType="application/json",

            accept="application/json",

            payload=payload,
        )

        status_code = response.get(
            "statusCode",
            200,
        )

        returned_session_id = response.get(
            "runtimeSessionId",
            session_id,
        )

        content_type = response.get(
            "contentType",
            "",
        )

        # --------------------------------
        # Consume StreamingBody
        # --------------------------------

        with closing(response["response"]) as stream:

            if not 200 <= status_code < 300:

                logger.warning(
                    "AgentCore returned status=%s",
                    status_code,
                )

                return error_response(
                    502,
                    "Agent runtime returned an error",
                    error_type="RuntimeResponseError",
                    session_id=session_id,
                )

            if (
                content_type.split(";")[0]
                .strip()
                .lower()
                != "application/json"
            ):

                return error_response(
                    502,
                    "Unsupported agent response format",
                    error_type="UnsupportedContentType",
                    session_id=session_id,
                )

            raw_response = stream.read(
                MAX_RESPONSE_BYTES + 1
            )

            if len(raw_response) > MAX_RESPONSE_BYTES:

                return error_response(
                    502,
                    "Agent response exceeds size limit",
                    error_type="ResponseTooLarge",
                    session_id=session_id,
                )

        # --------------------------------
        # Decode JSON response
        # --------------------------------

        agent_result = json.loads(
            raw_response.decode("utf-8")
        )

        logger.info(
            "AgentCore invocation completed: request_id=%s",
            request_id,
        )

        # --------------------------------
        # Return Lambda result
        # --------------------------------

        return {
            "statusCode": 200,
            "body": {
                "status": "success",
                "sessionId": returned_session_id,
                "qualifier": qualifier,
                "agentResult": agent_result,
            },
        }

    # ------------------------------------
    # AWS service errors
    # ------------------------------------

    except ClientError as exc:

        aws_error_code = exc.response.get(
            "Error",
            {},
        ).get(
            "Code",
            "UnknownError",
        )

        logger.warning(
            "AgentCore service error: code=%s request_id=%s",
            aws_error_code,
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

        return error_response(
            status_map.get(
                aws_error_code,
                502,
            ),
            "AgentCore invocation failed",
            error_type=aws_error_code,
            session_id=session_id,
        )

    # ------------------------------------
    # Network and timeout errors
    # ------------------------------------

    except (
        ConnectTimeoutError,
        ReadTimeoutError,
    ):

        logger.warning(
            "AgentCore request timed out: request_id=%s",
            request_id,
        )

        return error_response(
            504,
            "Agent runtime request timed out",
            error_type="AgentCoreTimeout",
            session_id=session_id,
        )

    # ------------------------------------
    # Invalid response
    # ------------------------------------

    except (
        json.JSONDecodeError,
        UnicodeDecodeError,
        KeyError,
    ):

        logger.warning(
            "Invalid AgentCore response: request_id=%s",
            request_id,
        )

        return error_response(
            502,
            "Agent runtime returned an invalid response",
            error_type="InvalidAgentResponse",
            session_id=session_id,
        )

    # ------------------------------------
    # Other AWS SDK errors
    # ------------------------------------

    except BotoCoreError as exc:

        logger.warning(
            "AWS SDK error: type=%s request_id=%s",
            type(exc).__name__,
            request_id,
        )

        return error_response(
            502,
            "Unable to communicate with AgentCore",
            error_type="AgentCoreSDKError",
            session_id=session_id,
        )
