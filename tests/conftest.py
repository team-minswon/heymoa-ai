"""테스트 계층을 디렉토리로 나누고 마커는 자동으로 붙입니다.

`pytest tests/unit`도 되고 `-m "not e2e"`도 됩니다. 둘 중 하나를 고르는 게 아니라 둘 다 씁니다.

Postgres fixture가 여기 있는 이유는 앱이 멱등성 캐시를 쓰면서 e2e도 DB가 필요해졌기 때문입니다.
`TEST_DATABASE_URL`이 있으면 그걸 쓰고, 없으면 `infra/compose.test.yml`을 띄웁니다.
"""

import os
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from heymoa.infrastructure.config.settings import EnvSettings

MARKERS = {
    "unit": "unit",
    "integration": "integration",
    "e2e": "e2e",
    "evaluation": "eval",
}
"""폴더 이름 → 마커 이름입니다.

**둘이 같다고 가정하지 않습니다.** `tests/eval`을 `tests/evaluation`으로 옮겼을 때
자동 판정이 조용히 멈춰서, 과금되는 111개가 기본 실행에 그대로 걸렸습니다.
폴더를 더하면 이 표에도 한 줄을 더합니다. 대조하던 검사는 v005에서 걷었습니다.
"""

BENCHMARKS = "benchmarks"
"""이 폴더의 테스트는 계층 마커에 더해 `benchmark` 를 받습니다.

벤치마크는 연구·보고서용(`exp/*`)이라 기본 실행과 짝 검사에 끼지 않고, 2단계 관문에서
`-m "benchmark and not eval"` 로 따로 돕니다.
"""

LOAD = "load"
"""이 폴더는 부하 실험 하네스입니다. 기본 실행에서 빠지고 `load` 마커로 따로 돕니다."""

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = ROOT / "infra"
COMPOSE_FILE = "compose.test.yml"
SERVICE = "postgres"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        parts = Path(str(item.fspath)).parts
        if BENCHMARKS in parts:
            item.add_marker(pytest.mark.benchmark)
        if LOAD in parts:
            item.add_marker(pytest.mark.load)
        for folder, marker in MARKERS.items():
            if folder in parts:
                item.add_marker(getattr(pytest.mark, marker))
                break


@pytest.fixture(autouse=True)
def _ignore_developer_dotenv(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    """**개발자 로컬 `.env`가 테스트 결과를 바꾸지 않게 합니다.**

    `Settings`의 `env_file=".env"`가 리포 루트의 파일을 읽습니다. 그래서 키를 채워둔
    사람과 안 채운 사람에게 결과가 달라집니다. 실제로 `.env`에 Langfuse 키가 생기자
    `test_2턴이_이어지고...`가 깨졌습니다 — 프롬프트 링크 경로가 켜지면서 모델이 받는
    입력이 메시지 목록에서 `ChatPromptValue`로 바뀌었기 때문입니다. CI에는 `.env`가
    없으니 초록이고 로컬만 빨간, 가장 나쁜 종류의 실패였습니다.

    `chdir`이 아니라 `env_file`을 끄는 이유는 상대 경로를 쓰는 테스트가 있어서입니다
    (계약 대조가 `../docs`를 봅니다). cwd를 옮기면 그쪽이 대신 깨집니다.

    진짜 환경변수는 그대로 둡니다. 그건 CI가 의도적으로 넣는 것입니다.

    **영역별 설정을 하나씩 끕니다.** 각각이 `BaseSettings`라 자기 `.env`를 따로 읽습니다 —
    하나만 끄면 나머지가 여전히 개발자 `.env`를 봅니다.

    **`env_file`을 끄는 것으로는 부족합니다.** import 시점에 `load_dotenv()`를 부르는
    의존이 있으면 `.env`가 진짜 환경변수가 되어 `env_file`과 무관하게 읽힙니다.
    그래서 `.env`에 적힌 키를 **unit에서만** 지웁니다.

    unit으로 좁히는 이유는 통합·e2e가 `DATABASE_URL`을 정당하게 쓰기 때문입니다.
    아무것도 안 띄우는 unit만 개발자 환경과 무관해야 합니다.
    """
    for cls in _env_settings_classes():
        monkeypatch.setattr(cls, "model_config", cls.model_config | {"env_file": None})
    # 키 삭제는 unit에만 겁니다. 통합·e2e는 `DATABASE_URL` 같은 것을 정당하게 씁니다.
    if "unit" in Path(str(request.node.fspath)).parts:
        for key in _dotenv_keys():
            monkeypatch.delenv(key, raising=False)


def _env_settings_classes() -> Iterator[type[EnvSettings]]:
    """영역별 설정 전부입니다. 각각이 자기 `.env`를 따로 읽습니다."""
    stack: list[type[EnvSettings]] = [EnvSettings]
    while stack:
        cls = stack.pop()
        yield cls
        stack.extend(cls.__subclasses__())


def _dotenv_keys() -> tuple[str, ...]:
    """개발자 `.env`가 정의한 이름들입니다. 값은 안 봅니다."""
    path = ROOT / ".env"
    if not path.exists():
        return ()
    return tuple(
        line.split("=", 1)[0].strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if "=" in line and not line.lstrip().startswith("#")
    )


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    """띄우는 것도 준비 코드가 합니다. 사람이 먼저 컨테이너를 올려둘 필요가 없습니다.

    이미지와 확장은 `infra/compose.test.yml`이 갖습니다. 여기에 한 벌 더 적으면 둘이
    갈라지고, 갈라진 쪽은 통과하는데 배포에서 틀립니다.
    """
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        yield url
        return

    compose = pytest.importorskip("testcontainers.compose")
    with compose.DockerCompose(COMPOSE, compose_file_name=COMPOSE_FILE) as stack:
        host, port = stack.get_service_host_and_port(SERVICE, 5432)
        yield f"postgresql+psycopg://heymoa:heymoa@{host}:{port}/heymoa_ai_test"


VALKEY_IMAGE = "valkey/valkey:9.1"
"""운영 ElastiCache 와 같은 판입니다. `compose.test.yml` 에 안 붙입니다 — 스트림 하나뿐이라
컨테이너 하나를 코드로 띄우는 쪽이 짧습니다."""


@pytest.fixture(scope="session")
def valkey_url() -> Iterator[str]:
    """턴 스트림이 쓰는 Valkey 입니다. `TEST_VALKEY_URL` 이 있으면 그것을 씁니다."""
    url = os.environ.get("TEST_VALKEY_URL")
    if url:
        yield url
        return

    redis = pytest.importorskip("testcontainers.redis")
    with redis.RedisContainer(VALKEY_IMAGE) as container:
        host = container.get_container_host_ip()
        port = container.get_exposed_port(container.port)
        yield f"redis://{host}:{port}/0"


@pytest.fixture(scope="session")
def schema(database_url: str) -> str:
    """스키마를 세웁니다. 테스트 순서에 기대지 않도록 fixture로 올렸습니다."""
    result = subprocess.run(
        ["uv", "run", "alembic", "upgrade", "head"],
        cwd=ROOT,
        env={**os.environ, "DATABASE_URL": database_url},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return database_url


@pytest.fixture
def migrated(schema: str) -> str:
    """빈 DB를 줍니다.

    `TEST_DATABASE_URL`로 같은 DB를 재사용하면 지난 실행이 남긴 결과가 멱등성 캐시에
    걸려서 분석을 아예 안 돕니다. 컨테이너를 띄울 땐 매번 새 DB라 안 드러납니다.
    """
    engine = create_engine(schema)
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE analysis_results"))
    engine.dispose()
    return schema
