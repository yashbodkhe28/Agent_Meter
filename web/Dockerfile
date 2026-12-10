# AgentMeter web app. Build from the repo root:
#   docker build -f web/Dockerfile -t agentmeter-web .
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends git bash && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY web/requirements.txt web/requirements.txt
RUN pip install --no-cache-dir --default-timeout=120 --retries 10 -r web/requirements.txt
# The harness is copied as is; the web app only imports it.
COPY agentmeter/ agentmeter/
COPY bench/tasks/ bench/tasks/
COPY web/ web/
# The server runs as root inside the container and holds the keys. Every command the agent runs
# (its shell, tests, git) runs as the unprivileged "agent" user, which cannot read the server's
# environment, memory or database. See web/runner.py (_AgentSubprocess).
RUN useradd --no-create-home --shell /usr/sbin/nologin agent \
 && mkdir -p /app/web/data/workspaces && chmod 711 /app/web/data /app/web/data/workspaces
ENV PYTHONUNBUFFERED=1 AGENTMETER_WEB_DATA=/app/web/data
EXPOSE 8000
CMD ["sh", "-c", "uvicorn web.server:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
