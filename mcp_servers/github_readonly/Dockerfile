FROM python:3.11-slim

WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY mcp_servers ./mcp_servers
COPY AGENTS.md .

ENV MCP_TRANSPORT=streamable-http \
    PORT=8081 \
    FIXTURE_MODE=true
EXPOSE 8081
CMD ["python", "-m", "mcp_servers.github_readonly"]
