# 내부 전용 서비스. public edge가 아니므로 TLS·CORS 계층이 없다.
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app

# 의존성 레이어를 소스와 분리해 캐시를 살린다
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-install-project --no-dev

COPY src ./src
COPY migrations ./migrations
COPY alembic.ini ./
RUN uv sync --frozen --no-dev

ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8000

# 마이그레이션은 여기서 돌리지 않는다 — compose/배포의 별도 스텝이다.
# 인스턴스가 여러 개면 동시에 마이그레이션이 돌아 서로를 밟는다.
CMD ["uvicorn", "heymoa_ai.presentation.app:app", "--host", "0.0.0.0", "--port", "8000"]
