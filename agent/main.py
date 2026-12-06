
import logging
import platform
from datetime import datetime, timezone

from bedrock_agentcore import BedrockAgentCoreApp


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


# ----------------------------------------
# Agent entrypoint
# ----------------------------------------

@app.entrypoint
def invoke(payload: dict) -> dict:

    logger.info("Received agent invocation")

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
