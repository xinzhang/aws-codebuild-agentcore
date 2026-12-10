FROM python:3.12-slim

# Claude Code on Amazon Bedrock. No Anthropic API key.
# ANTHROPIC_MODEL is the Australia geo profile for Claude Sonnet 4.6.
# CDK sets the same variables on the runtime and can override the model id.
# https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-sonnet-4-6.html

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    CLAUDE_CODE_USE_BEDROCK=1 \
    AWS_REGION=ap-southeast-2 \
    AWS_DEFAULT_REGION=ap-southeast-2 \
    ANTHROPIC_MODEL=au.anthropic.claude-sonnet-4-6 \
    ANTHROPIC_DEFAULT_SONNET_MODEL=au.anthropic.claude-sonnet-4-6 \
    CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 \
    TASKS_ROOT=/opt/tasks \
    CLAUDE_TIMEOUT_SECONDS=600 \
    CLAUDE_MAX_TURNS=20

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        git \
        jq \
        ripgrep \
    && rm -rf /var/lib/apt/lists/*

# Current Node.js LTS (linux/arm64). AgentCore Runtime is ARM64.
ARG NODE_VERSION=26.15.0
RUN curl -fsSL "https://nodejs.org/dist/v${NODE_VERSION}/node-v${NODE_VERSION}-linux-arm64.tar.gz" \
    | tar -xz -C /usr/local --strip-components=1 \
    && node --version \
    && npm --version

ARG CLAUDE_CODE_VERSION=2.1.337
RUN npm install --global "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" \
    && claude --version

COPY agents/coding_agent/requirements.txt /tmp/requirements.txt
RUN python -m pip install --no-cache-dir -r /tmp/requirements.txt \
    && python -m pip install --no-cache-dir pytest==8.3.5 ruff==0.17.6 \
    && rm /tmp/requirements.txt

COPY agents/coding_agent/server.py \
    agents/coding_agent/service.py \
    agents/coding_agent/request.py \
    agents/coding_agent/claude_run.py \
    agents/coding_agent/workspace.py \
    agents/coding_agent/spans.py \
    /app/

# Starting files only. Hidden tests live under evals/coding_agent/tasks/*/hidden_tests
# and are not copied into this image.
COPY evals/coding_agent/tasks/add_two/workspace /opt/tasks/add_two/workspace
COPY evals/coding_agent/tasks/fix_off_by_one/workspace /opt/tasks/fix_off_by_one/workspace
COPY evals/coding_agent/tasks/cli_upper/workspace /opt/tasks/cli_upper/workspace
COPY evals/coding_agent/tasks/extract_tax/workspace /opt/tasks/extract_tax/workspace
COPY evals/coding_agent/tasks/fix_username/workspace /opt/tasks/fix_username/workspace
COPY evals/coding_agent/tasks/parse_host_port/workspace /opt/tasks/parse_host_port/workspace
COPY evals/coding_agent/tasks/filter_even/workspace /opt/tasks/filter_even/workspace
COPY evals/coding_agent/tasks/fix_sort_score/workspace /opt/tasks/fix_sort_score/workspace
COPY evals/coding_agent/tasks/reject_blank/workspace /opt/tasks/reject_blank/workspace
COPY evals/coding_agent/tasks/word_count/workspace /opt/tasks/word_count/workspace

RUN groupadd --gid 10001 appuser \
    && useradd --uid 10001 --gid 10001 --create-home appuser \
    && chown -R appuser:appuser /app /opt/tasks

USER appuser

EXPOSE 8080

CMD ["opentelemetry-instrument", "python", "server.py"]
