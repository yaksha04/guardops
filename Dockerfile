FROM node:20-alpine AS ui
WORKDIR /ui
COPY dashboard/package.json dashboard/package-lock.json* ./
RUN npm install
COPY dashboard/ .
RUN npm run build

FROM python:3.11-slim

WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY mcp_servers ./mcp_servers
COPY policy ./policy
COPY AGENTS.md .
COPY --from=ui /ui/dist ./dashboard/dist

ENV GUARDOPS_BIND_HOST=0.0.0.0 \
    FIXTURE_MODE=true \
    OPA_URL=http://opa:8181 \
    PORT=8000
EXPOSE 8000
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
