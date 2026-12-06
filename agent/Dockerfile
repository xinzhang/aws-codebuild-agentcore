
FROM python:3.12-slim

# Python runtime configuration

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Install application dependencies first
# to improve Docker layer caching

COPY requirements.txt .

RUN python -m pip install \
    --no-cache-dir \
    -r requirements.txt

# Create a non-root application user

RUN groupadd --gid 10001 appuser \
    && useradd \
        --uid 10001 \
        --gid 10001 \
        --create-home \
        appuser

# Copy application source code

COPY --chown=appuser:appuser main.py .

# Run as a non-root user

USER appuser

# AgentCore default HTTP port

EXPOSE 8080

# Start AgentCore HTTP application under ADOT auto-instrumentation,
# so traces are exported to CloudWatch (AgentCore Observability).

CMD ["opentelemetry-instrument", "python", "main.py"]
