ARG SUPERSET_VERSION=6.1.0
FROM apache/superset:${SUPERSET_VERSION}

# Driver Postgres untuk metadata & gudang. Image "lean" sejak Superset 4.1 tidak selalu membawanya; dipasang hanya bila belum ada.
USER root
RUN set -eux; \
    PY=python; [ -x /app/.venv/bin/python ] && PY=/app/.venv/bin/python; \
    if ! "$PY" -c "import psycopg2" 2>/dev/null; then \
      if command -v uv >/dev/null 2>&1; then uv pip install --python "$PY" --no-cache psycopg2-binary; \
      else "$PY" -m ensurepip >/dev/null 2>&1 || true; "$PY" -m pip install --no-cache-dir psycopg2-binary; fi; \
    fi
USER superset
