# SmartHealth Embedder service image (build context = repository root).
#
#   docker build -f services/embedder/Dockerfile -t smarthealth-embedder:phase4 .
#
# Carries ONLY the shared `libs/` package and this service's own package, plus the ONNX
# model baked at a PINNED revision. At runtime the image never contacts the Hugging Face
# Hub (HF_HUB_OFFLINE=1), so it starts and serves with `--network none` (D-06, D-07).
#
# Model variants are a build-argument change, not a code change: the D-07 fallback is
#   --build-arg MODEL_NAME=sentence-transformers/all-MiniLM-L6-v2 --build-arg MODEL_REPO=... \
#   --build-arg MODEL_REVISION=<sha> --build-arg MODEL_FILES=...
FROM python:3.12-slim

ARG MODEL_NAME=BAAI/bge-small-en-v1.5
ARG MODEL_REPO=Qdrant/bge-small-en-v1.5-onnx-Q
ARG MODEL_REVISION=aa8f8b060edb00e03bfdd08813a2949946c8ba55
ARG MODEL_FILES=config.json,model_optimized.onnx,special_tokens_map.json,tokenizer.json,tokenizer_config.json

WORKDIR /app

COPY pyproject.toml README.md ./
COPY libs ./libs
COPY services/__init__.py ./services/__init__.py
COPY services/embedder ./services/embedder

# Wheels exist for everything in the base dependency list on this base image; the
# compiler is installed only for the install step and removed again to keep the image small.
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && pip install --no-cache-dir ".[embedder]" \
    && apt-get purge -y --auto-remove build-essential \
    && rm -rf /var/lib/apt/lists/*

# Bake the model at a pinned commit (T-04-24). fastembed itself cannot pin a revision and
# rejects a plain Hub cache offline (research Pattern 4), but it loads a snapshot directory
# through specific_model_path, so the snapshot is symlinked to a stable path.
RUN MODEL_REPO="${MODEL_REPO}" MODEL_REVISION="${MODEL_REVISION}" MODEL_FILES="${MODEL_FILES}" \
    python -c "import os; from huggingface_hub import snapshot_download as s; p = s(repo_id=os.environ['MODEL_REPO'], revision=os.environ['MODEL_REVISION'], cache_dir='/opt/hf', allow_patterns=os.environ['MODEL_FILES'].split(',')); os.symlink(p, '/opt/model')" \
    && chmod -R a+rX /opt/hf

ENV HF_HUB_OFFLINE=1 \
    TOKENIZERS_PARALLELISM=false \
    EMBEDDER_MODEL_NAME=${MODEL_NAME} \
    EMBEDDER_MODEL_REVISION=${MODEL_REVISION} \
    EMBEDDER_MODEL_PATH=/opt/model

# The build fails here if the pinned files are incomplete or the offline load breaks.
RUN python -m services.embedder.selfcheck

RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin embedder
USER embedder

EXPOSE 8000

# One uvicorn worker: one copy of the model in one memory-capped process (so no
# PROMETHEUS_MULTIPROC_DIR and no WEB_CONCURRENCY anywhere).
CMD ["uvicorn", "services.embedder.app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
