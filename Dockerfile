# ==================== 构建阶段 ====================
FROM python:3.14-slim AS builder

WORKDIR /app

RUN pip install --no-cache-dir uv==0.14.0

ENV UV_COMPILE_BYTECODE=1 UV_PROJECT_ENVIRONMENT=/usr/local
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

# ==================== 运行阶段 ====================
FROM python:3.14-slim AS runner

WORKDIR /app

RUN groupadd -r travelogue && useradd -r -g travelogue travelogue

COPY --from=builder /usr/local/lib/python3.14/site-packages /usr/local/lib/python3.14/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin

COPY . .

RUN mkdir -p uploads && chown -R travelogue:travelogue /app

USER travelogue

EXPOSE 8000

CMD ["gunicorn", "-k", "uvicorn.workers.UvicornWorker", "-w", "4", "-b", "0.0.0.0:8000", "app.main:app"]
