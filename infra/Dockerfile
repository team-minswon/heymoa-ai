# 내부 전용 서비스. public edge가 아니므로 TLS·CORS 계층이 없다.
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app

# 의존성 레이어를 소스와 분리해 캐시를 살린다
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-install-project --no-dev --no-group benchmarks

COPY src ./src
COPY migrations ./migrations
COPY alembic.ini ./
# 배포가 부르는 것만 넣습니다. `harness_loop`는 개발용이라 이미지에 안 들어갑니다.
# `live_reprocess.py` 는 운영자가 배포된 컨테이너에서 대기 칸을 당길 때 부릅니다.
COPY scripts/__init__.py scripts/register_prompts.py scripts/activate_prompts.py scripts/live_reprocess.py scripts/check_settings.py ./scripts/
RUN uv sync --frozen --no-dev --no-group benchmarks

ENV PATH="/app/.venv/bin:$PATH"

# OTel 계측 패키지는 `pyproject.toml`이 갖는다. 여기서 `opentelemetry-bootstrap -a install`을
# 부르지 않는다 — 그것은 `python -m pip`을 부르는데 이 venv에는 pip이 없어서 전부 실패하고,
# bootstrap이 종료 코드를 안 봐서 **빌드는 성공한 채 계측이 하나도 없는 이미지가 나온다.**

EXPOSE 8000

# 마이그레이션은 여기서 돌리지 않는다 — compose/배포의 별도 스텝이다.
# 인스턴스가 여러 개면 동시에 마이그레이션이 돌아 서로를 밟는다.
#
# `opentelemetry-instrument`로 감싼다. 이 래퍼가 프로세스 시작 시점에 OTEL_* 환경변수를
# 읽어 exporter와 계측을 세운다 — 앱 코드에는 계측 코드가 없다.
#
# uvicorn `--workers`를 쓰지 않는다. fork 때문에 계측이 깨진다. 늘려야 하면 워커가 아니라
# 컨테이너를 늘린다.
CMD ["opentelemetry-instrument", "uvicorn", "heymoa.main:app", "--host", "0.0.0.0", "--port", "8000"]
