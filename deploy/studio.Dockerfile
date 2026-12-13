# syntax=docker/dockerfile:1.7
# Studio image in server mode: Python (standard library), git, uv, the Docker client (build, push, compose)
# and Claude Code (Developer agent: builds the described applications).
FROM docker:29-cli AS dockercli

FROM python:3.12-slim
# Debian mirrors over HTTPS: company networks often block outgoing HTTP (port 80).
RUN sed -i 's#http://deb.debian.org#https://deb.debian.org#g' /etc/apt/sources.list.d/debian.sources \
 && apt-get update \
 && apt-get install -y --no-install-recommends git ca-certificates curl \
 && rm -rf /var/lib/apt/lists/*
COPY --from=dockercli /usr/local/bin/docker /usr/local/bin/docker
COPY --from=dockercli /usr/local/libexec/docker/cli-plugins /usr/local/libexec/docker/cli-plugins
COPY --from=ghcr.io/astral-sh/uv:0.12 /uv /uvx /bin/
# Claude Code (native binary, without Node.js), downloaded with curl and checked against its published SHA-256 hash:
# the official installer finishes the installation with its own HTTP client, refused behind the network proxy.
RUN set -eu; base=https://downloads.claude.ai/claude-code-releases; \
    version=$(curl -fsSL "$base/latest"); \
    platform="linux-$(uname -m | sed 's/x86_64/x64/; s/aarch64/arm64/')"; \
    curl -fsSL "$base/$version/manifest.json" -o /tmp/manifest.json; \
    sum=$(python -c "import json, sys; print(json.load(open('/tmp/manifest.json'))['platforms'][sys.argv[1]]['checksum'])" "$platform"); \
    curl -fsSL "$base/$version/$platform/claude" -o /usr/local/bin/claude; \
    echo "$sum  /usr/local/bin/claude" | sha256sum -c -; \
    chmod 755 /usr/local/bin/claude; rm /tmp/manifest.json; claude --version

WORKDIR /opt/utilsparc-studio
COPY scripts ./scripts
COPY templates ./templates
COPY studio ./studio
# The Claude Code plugin (Developer and Writer agents): skills, agents, commands, hooks, manifest.
COPY skills ./skills
COPY agents ./agents
COPY commands ./commands
COPY hooks ./hooks
COPY .claude-plugin ./.claude-plugin

# /data: generated applications, application registry, settings, uv cache (persistent volume).
ENV APP_HARNESS_HOME=/data \
    UTILSPARC_MODE=server \
    DOCKER_CONFIG=/data/docker-config \
    UV_CACHE_DIR=/data/cache/uv \
    CLAUDE_CONFIG_DIR=/data/claude \
    DISABLE_AUTOUPDATER=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
RUN mkdir -p /data/apps /srv/caddy-sites && git config --system init.defaultBranch main
VOLUME /data
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import socket; socket.create_connection(('127.0.0.1', 8765), 2).close()"]
CMD ["python", "studio/server.py", "--host", "0.0.0.0", "--port", "8765", "--parent", "/data/apps"]
