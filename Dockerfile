# One image: the API and the built dashboard (docs/TRD.md section 10).

FROM node:24-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    CITEGATE_WEB_DIR=/app/web/dist
WORKDIR /app
COPY requirements.txt ./
RUN pip install -r requirements.txt
COPY citegate/ citegate/
COPY --from=web /web/dist web/dist
RUN useradd --uid 10001 --no-create-home citegate
USER citegate
# Migrations take an advisory lock, so starting several instances at once is safe.
CMD ["sh", "-c", "python -m citegate.db migrate && exec python -m citegate"]
