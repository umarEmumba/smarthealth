# SmartHealth Knowledge service image (build context = repository root).
#
#   docker build -f services/knowledge/Dockerfile .
#
# One image per service: it carries ONLY the shared `libs/` package and this
# service's own package — never another service's code, never `infra/`, never
# any key material (.dockerignore keeps `infra/secrets` and `*.pem` out of the
# build context altogether). Base: python:3.12-slim, as in Phase 1.
FROM python:3.12-slim

WORKDIR /app

# System deps needed to build wheels for asyncpg / cryptography / bcrypt on slim.
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md ./
COPY libs ./libs
COPY services/__init__.py ./services/__init__.py
COPY services/knowledge ./services/knowledge
# The committed corpus (manifest and PDFs) the ingestion worker reads at /app/data/corpus (05-08).
COPY data/corpus ./data/corpus
# The golden query set and the relevance bar the evaluation CLI reads inside the container (06-08, OD-3).
COPY data/golden ./data/golden

# The `knowledge` extra carries pgvector (pinned in pyproject.toml, approved at the 04-05
# package-legitimacy gate, D-12); it is declared now and used from Phase 5. The base
# dependencies stay unchanged, so no other service image gains it.
RUN pip install --no-cache-dir ".[knowledge]"

# Run as a non-root user (T-04-32). The Prometheus multiprocess directory is under /tmp,
# which this user can write.
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin knowledge
USER knowledge

# Migrations run before the server starts, so a container never serves traffic
# against a schema that is behind its code. gunicorn with the uvicorn worker
# class per CLAUDE.md; async workers, so the count is NOT the sync-WSGI formula.
# Two workers by default (D-14). Prometheus multiprocess mode (CR-02): the directory
# variable is exported here, in the default command only, before gunicorn starts
# (prometheus_client picks its value class at import), so every /metrics scrape is
# the SUM over both workers. Processes that reuse this image with a command
# override (workers, consumers) never see the variable and keep their
# single-process registry. The gunicorn hooks empty the directory at start and
# mark dead workers.
CMD ["sh", "-c", "alembic -c services/knowledge/migrations/alembic.ini upgrade head && export PROMETHEUS_MULTIPROC_DIR=/tmp/prometheus-multiproc && mkdir -p \"$PROMETHEUS_MULTIPROC_DIR\" && exec gunicorn -c python:libs.observability.gunicorn_conf -k uvicorn.workers.UvicornWorker -w ${WEB_CONCURRENCY:-2} -b 0.0.0.0:8000 services.knowledge.app:app"]
