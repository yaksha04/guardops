FROM debian:bookworm-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl \
    && curl -fsSL -o /usr/local/bin/opa https://openpolicyagent.org/downloads/v0.70.0/opa_linux_amd64_static \
    && chmod +x /usr/local/bin/opa \
    && rm -rf /var/lib/apt/lists/*

COPY policy/ /policies/
EXPOSE 8181
CMD ["opa", "run", "--server", "--addr", "0.0.0.0:8181", "/policies"]
