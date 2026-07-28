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

# 설치된 라이브러리를 보고 필요한 OTel 계측 패키지를 채운다 (APP-255).
# `uv sync` 뒤에 와야 한다 — 무엇이 깔렸는지를 보고 정하기 때문이다.
RUN opentelemetry-bootstrap -a install

EXPOSE 8000

# 마이그레이션은 여기서 돌리지 않는다 — compose/배포의 별도 스텝이다.
# 인스턴스가 여러 개면 동시에 마이그레이션이 돌아 서로를 밟는다.
#
# `opentelemetry-instrument`로 감싼다. 이 래퍼가 프로세스 시작 시점에 OTEL_* 환경변수를
# 읽어 exporter와 계측을 세운다 — 앱 코드에는 계측 코드가 없다.
#
# uvicorn `--workers`를 쓰지 않는다. fork 때문에 계측이 깨진다. 늘려야 하면 워커가 아니라
# 컨테이너를 늘린다.
CMD ["opentelemetry-instrument", "uvicorn", "heymoa_ai.presentation.app:app", "--host", "0.0.0.0", "--port", "8000"]
