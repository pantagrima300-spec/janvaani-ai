# JanVaani AI backend image. NOT BUILT OR RUN during development (no Docker on the dev machine): see docs/DEPLOYMENT.md.
# The dev suite ran on Python 3.14.0; the tag below is unverified until you build it.
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Unprivileged user; the app writes nothing to disk, so the container can also run with a read-only root filesystem.
RUN groupadd --system --gid 10001 app && useradd --system --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app

COPY requirements.txt ./
RUN pip install -r requirements.txt

COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app

USER app
EXPOSE 8000

# FORWARDED_ALLOW_IPS (set in docker-compose.yml) must list only the reverse proxy's address, never "*".
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
