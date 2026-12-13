# Multi-stage build: UI with Node, API with Python. Run: docker compose -f deploy/docker-compose.yml up -d
FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 UV_LINK_MODE=copy UTP_HOST=0.0.0.0 UTP_PORT=8800 \
    UTP_DATA_DIR=/data UTP_FRONTEND_DIST=/app/frontend/dist UTP_SECRETS_BACKEND=keyring
RUN pip install --no-cache-dir uv
WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev
COPY backend/ ./
COPY --from=web /web/dist /app/frontend/dist
VOLUME ["/data"]
EXPOSE 8800
HEALTHCHECK CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8800/api/v1/health')"
CMD ["uv", "run", "--no-dev", "python", "-m", "app"]
