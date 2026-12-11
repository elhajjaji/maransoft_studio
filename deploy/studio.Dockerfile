# syntax=docker/dockerfile:1.7
# Image du Studio en mode serveur : Python (bibliothèque standard), git, uv, le client Docker (build, push, compose)
# et Claude Code (agent Développeur : construit les applications décrites).
FROM docker:29-cli AS dockercli

FROM python:3.12-slim
# Miroirs Debian en HTTPS : les réseaux d'entreprise bloquent souvent le HTTP sortant (port 80).
RUN sed -i 's#http://deb.debian.org#https://deb.debian.org#g' /etc/apt/sources.list.d/debian.sources \
 && apt-get update \
 && apt-get install -y --no-install-recommends git ca-certificates curl \
 && rm -rf /var/lib/apt/lists/*
COPY --from=dockercli /usr/local/bin/docker /usr/local/bin/docker
COPY --from=dockercli /usr/local/libexec/docker/cli-plugins /usr/local/libexec/docker/cli-plugins
COPY --from=ghcr.io/astral-sh/uv:0.12 /uv /uvx /bin/
# Claude Code (binaire natif, sans Node.js), téléchargé avec curl et vérifié par son empreinte SHA-256 publiée :
# l'installateur officiel termine l'installation avec son propre client HTTP, refusé derrière le proxy du réseau.
RUN set -eu; base=https://downloads.claude.ai/claude-code-releases; \
    version=$(curl -fsSL "$base/latest"); \
    platform="linux-$(uname -m | sed 's/x86_64/x64/; s/aarch64/arm64/')"; \
    curl -fsSL "$base/$version/manifest.json" -o /tmp/manifest.json; \
    sum=$(python -c "import json, sys; print(json.load(open('/tmp/manifest.json'))['platforms'][sys.argv[1]]['checksum'])" "$platform"); \
    curl -fsSL "$base/$version/$platform/claude" -o /usr/local/bin/claude; \
    echo "$sum  /usr/local/bin/claude" | sha256sum -c -; \
    chmod 755 /usr/local/bin/claude; rm /tmp/manifest.json; claude --version

WORKDIR /opt/unfabric-studio
COPY scripts ./scripts
COPY templates ./templates
COPY studio ./studio

# /data : applications générées, registre des applications, réglages, cache uv (volume persistant).
ENV APP_HARNESS_HOME=/data \
    UNFABRIC_MODE=server \
    DOCKER_CONFIG=/data/docker-config \
    UV_CACHE_DIR=/data/cache/uv \
    CLAUDE_CONFIG_DIR=/data/claude \
    DISABLE_AUTOUPDATER=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
RUN mkdir -p /data/apps && git config --system init.defaultBranch main
VOLUME /data
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import socket; socket.create_connection(('127.0.0.1', 8765), 2).close()"]
CMD ["python", "studio/server.py", "--host", "0.0.0.0", "--port", "8765", "--parent", "/data/apps"]
