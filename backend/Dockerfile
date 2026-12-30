# syntax=docker/dockerfile:1

FROM python:3.11-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /build

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY pyproject.toml /build/pyproject.toml
COPY app /build/app

RUN pip install --upgrade pip && pip install .


FROM python:3.11-slim AS runtime

ENV LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    PYTHONUTF8=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH"

WORKDIR /app

RUN groupadd --gid 10001 shefitops \
    && useradd --uid 10001 --gid shefitops --shell /bin/sh --create-home shefitops

COPY --from=builder /opt/venv /opt/venv
COPY --chown=shefitops:shefitops alembic.ini /app/alembic.ini
COPY --chown=shefitops:shefitops alembic /app/alembic
COPY --chown=shefitops:shefitops app /app/app

USER shefitops

EXPOSE 8000

CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
