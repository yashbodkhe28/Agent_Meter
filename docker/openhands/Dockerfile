# OpenHands SDK runtime for AgentMeter's OpenHands adapter.
# The task workspace and the agentmeter package are mounted at run time.
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends git tmux procps \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir --timeout 120 --retries 8 "openhands-sdk==1.68.0" "openhands-tools==1.68.0"
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /workspace
