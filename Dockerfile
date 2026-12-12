# syntax=docker/dockerfile:1
# Build:  docker build -t fintrack .                      (add  --build-arg WITH_FACE=1  for face matching)
# Run:    docker run -p 4173:4173 -v fintrack-data:/data --env-file backend/.env fintrack

# ---- 1. build the website (frontend/dist) -------------------------------------------------------------------------
FROM node:20-alpine AS web
WORKDIR /app
ARG SITE_URL=https://www.example.com
ENV SITE_URL=$SITE_URL
COPY package.json ./
COPY frontend ./frontend
RUN node frontend/scripts/build.js

# ---- 2. the app ---------------------------------------------------------------------------------------------------
FROM python:3.12-slim AS app
ARG WITH_FACE=0
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 \
    APP_ENV=production INSTANCE_DIR=/data PORT=4173
WORKDIR /app

COPY backend/requirements.txt backend/requirements-face.txt backend/
RUN pip install -r backend/requirements.txt \
 && if [ "$WITH_FACE" = "1" ]; then apt-get update && apt-get install -y --no-install-recommends libglib2.0-0 \
      && rm -rf /var/lib/apt/lists/* && pip install -r backend/requirements-face.txt; fi

COPY backend backend
COPY gunicorn.conf.py .
COPY --from=web /app/frontend/dist frontend/dist

# run as a normal user; /data holds the database and secret.key (mount a volume there and back it up)
RUN useradd --system --uid 10001 fintrack && mkdir /data && chown fintrack /data
USER fintrack
VOLUME /data
EXPOSE 4173

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import os,urllib.request as u; u.urlopen('http://127.0.0.1:'+os.environ['PORT']+'/health/ready', timeout=4)"

CMD ["gunicorn", "-c", "gunicorn.conf.py", "backend.wsgi:app"]
