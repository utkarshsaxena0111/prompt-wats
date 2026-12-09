FROM node:20-alpine AS web-build
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir .
COPY --from=web-build /web/dist ./web/dist
ENV MEDSUPPLY_WEB_DIST=/app/web/dist
# Render injects $PORT (default 10000 unless explicitly overridden).
ENV PORT=10000 PYTHONUNBUFFERED=1
RUN useradd --system --no-create-home app
USER app
EXPOSE 10000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import os,urllib.request;urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"10000\")}/health')" || exit 1
CMD ["sh","-c","exec uvicorn medsupply.api:app --no-proxy-headers --host 0.0.0.0 --port ${PORT:-10000}"]
