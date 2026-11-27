# PaperScout in one container: the built React page and the Django API on one port.
# Made for Render's free web service, which builds this file and gives the port in $PORT.
# See "Deployment" in README.md.

# 1. Build the React page.
FROM node:24-slim AS frontend
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# 2. The Django API, which also serves the page.
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.11.14 /uv /usr/local/bin/uv

RUN useradd --create-home --uid 1000 user
USER user
ENV HOME=/home/user \
    PYTHONUNBUFFERED=1 \
    UV_PYTHON_DOWNLOADS=never \
    UV_COMPILE_BYTECODE=1
WORKDIR /home/user/app

# Dependencies first, so changing the code does not reinstall them.
COPY --chown=user backend/pyproject.toml backend/uv.lock backend/
RUN cd backend && uv sync --frozen --no-dev
ENV PATH=/home/user/app/backend/.venv/bin:$PATH

COPY --chown=user backend/ backend/
COPY --chown=user deploy/ deploy/
COPY --chown=user --from=frontend /frontend/dist frontend/dist

# Settings for the deployed app. The secrets (DJANGO_SECRET_KEY, GROQ_API_KEY) are set in
# Render's Environment page, never here.
ENV DJANGO_DEBUG=false \
    DJANGO_ALLOWED_HOSTS=.onrender.com,localhost,127.0.0.1 \
    DJANGO_BEHIND_HTTPS_PROXY=true \
    LLM_PROVIDERS=groq

# The database with my saved papers (deploy/seed.json), Django's static files, and the
# ChromaDB library, all made while building, so the app starts ready. The library sync
# also downloads the embedding model (about 80 MB) into the image. The key is only for
# these commands; the running app uses the secret set on Render.
RUN cd backend \
    && export DJANGO_SECRET_KEY=build-only-not-used-by-the-running-app-0123456789abcdef \
    && python manage.py migrate --no-input \
    && python manage.py loaddata ../deploy/seed.json \
    && python manage.py collectstatic --no-input \
    && python manage.py library sync

# Render gives the port in $PORT; 7860 when it is not set (docker run on a laptop).
# One process, so only one writer uses SQLite and ChromaDB; threads serve requests side by
# side. Judging a paper takes up to a few minutes when Groq asks to wait, so the timeout is
# long.
EXPOSE 7860
CMD exec gunicorn config.wsgi --chdir backend --bind 0.0.0.0:${PORT:-7860} \
    --workers 1 --threads 4 --timeout 300
