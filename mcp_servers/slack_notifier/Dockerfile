FROM python:3.11-slim

WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY mcp_servers ./mcp_servers
COPY AGENTS.md .

ENV MCP_TRANSPORT=streamable-http \
    PORT=8082 \
    FIXTURE_MODE=true
EXPOSE 8082
CMD ["python", "-m", "mcp_servers.slack_notifier"]
