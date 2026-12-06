
import logging
import platform
from datetime import datetime, timezone

from bedrock_agentcore import BedrockAgentCoreApp
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode


# ----------------------------------------
# Application configuration
# ----------------------------------------

APP_NAME = "agentcore-echo-agent"
APP_VERSION = "1.0.0"


# ----------------------------------------
# Logging
# ----------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format=(
        "%(asctime)s "
        "%(levelname)s "
        "%(name)s "
        "%(message)s"
    ),
)

logger = logging.getLogger(__name__)


# ----------------------------------------
# AgentCore HTTP Application
# ----------------------------------------

app = BedrockAgentCoreApp()

tracer = trace.get_tracer(APP_NAME, APP_VERSION)


# ----------------------------------------
# Agent entrypoint
# ----------------------------------------

@app.entrypoint
def invoke(payload: dict) -> dict:

    logger.info("Received agent invocation")

    # One span per invocation, so each request shows up as a readable
    # step in the trace (CloudWatch GenAI Observability / X-Ray), with
    # its input, output and outcome. Without ADOT running, the
    # OpenTelemetry API is a no-op and this costs nothing.
    with tracer.start_as_current_span("echo_agent.invoke") as span:

        span.set_attribute("agent.name", APP_NAME)
        span.set_attribute("agent.version", APP_VERSION)

        result = handle(payload)

        span.set_attribute("agent.status", result["status"])

        if result["status"] == "success":
            # Echo content is not sensitive. For a real agent, review
            # what user data is recorded on spans before keeping this.
            span.set_attribute("agent.input", result["input"])
            span.set_attribute("agent.output", result["response"])
            span.set_attribute("agent.input.length", len(result["input"]))
        else:
            span.set_attribute("agent.error", result["message"])
            span.set_status(Status(StatusCode.ERROR, result["message"]))

        return result


def handle(payload: dict) -> dict:

    prompt = payload.get("prompt", "")

    if not isinstance(prompt, str):
        return {
            "status": "error",
            "message": "prompt must be a string",
            "version": APP_VERSION,
        }

    if not prompt.strip():
        return {
            "status": "error",
            "message": "prompt is required",
            "version": APP_VERSION,
        }

    return {
        "status": "success",
        "agent": APP_NAME,
        "version": APP_VERSION,
        "input": prompt,
        "response": f"Echo: {prompt}",
        "architecture": platform.machine(),
        "timestamp": datetime.now(
            timezone.utc
        ).isoformat(),
    }


# ----------------------------------------
# Start HTTP server
# ----------------------------------------

if __name__ == "__main__":

    logger.info(
        "Starting %s version %s",
        APP_NAME,
        APP_VERSION,
    )

    app.run(
        host="0.0.0.0",
        port=8080,
    )
