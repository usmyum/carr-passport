# Two targets from one file:
#   dev   — what compose runs locally: dev tools, code mounted, reload.
#   prod  — what gets deployed: runtime deps only, non-root, several workers.
# Build prod with: docker build --target prod -t car-passport .

FROM python:3.13-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app


# ---- dev -------------------------------------------------------------------------
FROM base AS dev

COPY requirements.txt requirements-dev.txt ./
RUN pip install -r requirements-dev.txt

COPY . .

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"]


# ---- prod ------------------------------------------------------------------------
# Wheels are built in a throwaway stage so the final image has no compilers
# or pip caches, just the installed packages.
FROM base AS build

COPY requirements.txt .
RUN pip wheel --wheel-dir /wheels -r requirements.txt


FROM base AS prod

COPY --from=build /wheels /wheels
RUN pip install /wheels/* && rm -rf /wheels

# Never run as root: a compromised process can't touch the system.
RUN useradd --create-home --uid 10001 app
COPY --chown=app:app . .
USER app

EXPOSE 8000

# Workers per container (≈ CPU cores). Behind a load balancer, set
# FORWARDED_ALLOW_IPS to its address so client IPs (rate limits, logs) are
# the real ones; uvicorn reads it from the environment.
ENV WEB_CONCURRENCY=2

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"

# The background worker runs from this same image:
#   arq app.worker.WorkerSettings
# Migrations are a separate one-off step on deploy, never at start-up (two
# replicas starting at once would race):
#   alembic upgrade head
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers ${WEB_CONCURRENCY} --proxy-headers"]
