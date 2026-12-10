import logging
import os
import platform
from datetime import datetime, timezone

from bedrock_agentcore import BedrockAgentCoreApp
from strands import Agent, tool
from strands.models.bedrock import BedrockModel


# ----------------------------------------
# Application configuration
# ----------------------------------------

APP_NAME = "small-talker"
APP_VERSION = "1.0.0"

# On-demand Nova Micro in ap-southeast-2. The model card lists Sydney as an
# in-region endpoint and only publishes us./eu. geo profiles, so the
# foundation model ID is the right one here. Override with BEDROCK_MODEL_ID.
DEFAULT_MODEL_ID = "amazon.nova-micro-v1:0"

# Keep these in sync with lambda/handler.py and eval/agent_eval/categories.py.
JOKE_CATEGORIES = ("pun", "dad", "tech", "wordplay", "absurd")
ICEBREAKER_CATEGORIES = (
    "meeting-opener",
    "team-standup",
    "networking",
    "first-day",
)
KNOWN_CATEGORIES = frozenset(JOKE_CATEGORIES + ICEBREAKER_CATEGORIES)

STYLE_GUIDE = {
    "pun": "One line. A pun that turns on a double meaning. No setup paragraph.",
    "dad": "One line. A wholesome, groan-worthy dad joke. No extra commentary.",
    "tech": "One line. A kind joke about software, the cloud, or computers.",
    "wordplay": "One line. Wordplay or a twist on a common phrase. No preamble.",
    "absurd": "One line. A surreal, silly joke with an unexpected image.",
    "meeting-opener": (
        "One or two short lines. A friendly opener someone could say "
        "at the start of a meeting."
    ),
    "team-standup": (
        "One or two short lines. A light opener for a team standup "
        "that invites one person to share."
    ),
    "networking": (
        "One or two short lines. A warm opener for meeting someone at an event. "
        "Not a sales pitch."
    ),
    "first-day": (
        "One or two short lines. A kind opener for someone's first day on a team."
    ),
}

SYSTEM_PROMPT = """You are small-talker.

You write either a one-line joke or a short ice-breaker.
The category_style_guide tool has the rules for the category. Follow them.

Joke categories are pun, dad, tech, wordplay, and absurd.
Reply with exactly one line: the joke itself.

Ice-breaker categories are meeting-opener, team-standup, networking, and first-day.
Reply with one or two short, friendly lines a person could say out loud.

Do not add a label, quotation marks, or an explanation.
"""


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
# AgentCore HTTP application
# ----------------------------------------

# Strands emits OpenTelemetry spans on the process-wide tracer provider.
# opentelemetry-instrument (the container command) registers that provider.
# Do not create another TracerProvider here.

app = BedrockAgentCoreApp()


# ----------------------------------------
# Tool
# ----------------------------------------

@tool
def category_style_guide(category: str) -> str:
    """Look up how small-talker should write for a category.

    Call this before writing a joke or an ice-breaker.

    Args:
        category: Joke type or ice-breaker context.
    """

    return STYLE_GUIDE.get(
        category,
        "Unknown category. Do not invent a new format.",
    )


def kind_for(category: str) -> str | None:

    if category in JOKE_CATEGORIES:
        return "joke"

    if category in ICEBREAKER_CATEGORIES:
        return "ice-breaker"

    return None


# ----------------------------------------
# Model call
# ----------------------------------------

def generate_small_talk(prompt: str, category: str) -> str:
    """Ask the model for one joke or ice-breaker.

    The style-guide tool is invoked through the Strands agent so the
    tool-call span is part of the trace, not only described in the prompt.
    """

    model_id = os.environ.get("BEDROCK_MODEL_ID", DEFAULT_MODEL_ID)
    region = os.environ.get("AWS_REGION", "ap-southeast-2")

    model = BedrockModel(
        model_id=model_id,
        region_name=region,
        temperature=0.7,
        max_tokens=180,
        streaming=False,
    )

    agent = Agent(
        model=model,
        tools=[category_style_guide],
        system_prompt=SYSTEM_PROMPT,
        callback_handler=None,
        name=APP_NAME,
    )

    agent.tool.category_style_guide(category=category)

    result = agent(
        f"Category: {category}\n"
        f"What they want: {prompt}\n"
        "Write the line or lines now."
    )

    return _clean_text(str(result))


def _clean_text(raw: str) -> str:

    text = raw.strip()

    if len(text) >= 2 and text[0] == text[-1] and text[0] in {'"', "'"}:
        text = text[1:-1].strip()

    return text


def _fit_length(text: str, kind: str) -> str:
    """Jokes are one line. Ice-breakers are at most two."""

    lines = [line.strip() for line in text.splitlines() if line.strip()]

    if not lines:
        return ""

    if kind == "joke":
        return " ".join(lines)

    return "\n".join(lines[:2])


# ----------------------------------------
# Agent entrypoint
# ----------------------------------------

@app.entrypoint
def invoke(payload: dict) -> dict:

    logger.info("Received agent invocation")

    return handle(payload)


def handle(payload: dict) -> dict:

    if not isinstance(payload, dict):
        return _error("payload must be an object")

    prompt = payload.get("prompt")

    if not isinstance(prompt, str) or not prompt.strip():
        return _error("prompt is required")

    category = payload.get("category")

    if not isinstance(category, str) or not category.strip():
        return _error("category is required")

    category = category.strip()
    kind = kind_for(category)

    if kind is None:
        names = ", ".join(JOKE_CATEGORIES + ICEBREAKER_CATEGORIES)
        return _error(
            f"Unknown category '{category}'. Expected one of: {names}.",
            category=category,
        )

    logger.info(
        "Generating small talk: category=%s kind=%s",
        category,
        kind,
    )

    try:
        text = _fit_length(
            _clean_text(generate_small_talk(prompt.strip(), category)),
            kind,
        )
    except Exception:
        logger.exception("Model call failed for category=%s", category)
        return _error(
            "The model call failed",
            category=category,
        )

    if not text:
        return _error(
            "The model returned an empty response",
            category=category,
        )

    return {
        "status": "success",
        "agent": APP_NAME,
        "version": APP_VERSION,
        "category": category,
        "kind": kind,
        "text": text,
        "architecture": platform.machine(),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def _error(message: str, category: str | None = None) -> dict:

    body = {
        "status": "error",
        "agent": APP_NAME,
        "version": APP_VERSION,
        "message": message,
    }

    if category is not None:
        body["category"] = category

    return body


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
