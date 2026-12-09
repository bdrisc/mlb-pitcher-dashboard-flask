# syntax=docker/dockerfile:1

FROM python:3.10-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=10000

WORKDIR /app

RUN groupadd --system app && useradd --system --gid app --create-home app

COPY requirements.txt requirements-data.txt ./
RUN python -m pip install --upgrade pip && python -m pip install -r requirements-data.txt

COPY --chown=app:app . .
RUN python -c "from pathlib import Path; p = Path('scripts/docker-entrypoint.sh'); p.write_bytes(p.read_bytes().replace(b'\r\n', b'\n'))" \
    && chmod +x scripts/docker-entrypoint.sh

# Optional immutable scoped package. Normal builds do not fetch anything.
# Only nonsecret identifiers are build args; token is an ephemeral secret mount.
ARG TUNNELING_RELEASE_ASSET_URL=""
ARG TUNNELING_RELEASE_ARCHIVE_SHA256=""
ARG TUNNELING_PUBLIC_ENABLED="false"
RUN --mount=type=secret,id=tunneling_release_token \
    set -eu; \
    case "$TUNNELING_PUBLIC_ENABLED" in \
      true|1|yes|on) test -n "$TUNNELING_RELEASE_ASSET_URL"; test -n "$TUNNELING_RELEASE_ARCHIVE_SHA256";; \
    esac; \
    if [ -n "$TUNNELING_RELEASE_ASSET_URL" ] || [ -n "$TUNNELING_RELEASE_ARCHIVE_SHA256" ]; then \
        python scripts/tunneling_release_archive.py fetch \
          --url "$TUNNELING_RELEASE_ASSET_URL" \
          --sha256 "$TUNNELING_RELEASE_ARCHIVE_SHA256" \
          --token-file /run/secrets/tunneling_release_token \
          --out /opt/tunneling-package; \
    fi

USER app

EXPOSE 10000

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.getenv('PORT', '10000') + '/api/v1/live', timeout=4)"]

ENTRYPOINT ["./scripts/docker-entrypoint.sh"]
CMD ["gunicorn", "--config", "gunicorn.conf.py", "wsgi:app"]
