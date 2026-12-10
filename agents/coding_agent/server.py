import logging

from bedrock_agentcore import BedrockAgentCoreApp
from service import APP_NAME, APP_VERSION, handle

# Strands is not used here. opentelemetry-instrument registers the tracer
# provider, and service.py writes spans on that provider.

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)

logger = logging.getLogger(__name__)

app = BedrockAgentCoreApp()


@app.entrypoint
def invoke(payload: dict) -> dict:
    logger.info("Received agent invocation")
    return handle(payload)


if __name__ == "__main__":
    logger.info("Starting %s version %s", APP_NAME, APP_VERSION)
    app.run(host="0.0.0.0", port=8080)
