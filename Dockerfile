# LoanFlow AI - isolated LOCAL demo image (SIMULATED banking, synthetic data, mock LLM).
# NOT a production image. See docs/CONTAINER.md. Untested in this repository's CI: no container build was run.
# Base image pinned by digest (python:3.12-slim index digest as published on Docker Hub, read 2026-12-22). The digest freezes the
# base layers for reproducibility; it also freezes their security patches, so refresh it deliberately (Dependabot 'docker' ecosystem).
FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    LOANFLOW_LOCAL_DIR=/data LOANFLOW_LLM_PROVIDER=mock

WORKDIR /app
# Reproducible install: every dependency is pinned with sha256 hashes (requirements-app.lock).
COPY requirements-app.lock ./
RUN pip install --require-hashes -r requirements-app.lock

COPY pyproject.toml README.md LICENSE ./
COPY src ./src
COPY config ./config
COPY evals ./evals
COPY scripts/container_entry.py scripts/setup_demo.py ./scripts/
RUN pip install --no-deps -e . \
    && useradd --uid 10001 --create-home --shell /usr/sbin/nologin loanflow \
    && mkdir /data && chown loanflow:loanflow /data

USER 10001
VOLUME ["/data"]
EXPOSE 8501
HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --retries=3 \
    CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8501/_stcore/health', timeout=3); u.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=3)"
CMD ["python", "scripts/container_entry.py"]
