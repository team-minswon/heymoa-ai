"""테스트 계층을 디렉토리로 나누고 마커는 자동으로 붙입니다.

`pytest tests/unit`도 되고 `-m "not e2e"`도 됩니다. 둘 중 하나를 고르는 게 아니라 둘 다 씁니다.

Postgres fixture가 여기 있는 이유는 앱이 멱등성 캐시를 쓰면서 e2e도 DB가 필요해졌기 때문입니다.
`TEST_DATABASE_URL`이 있으면 그걸 쓰고 없으면 컨테이너를 띄웁니다.
"""

import os
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from heymoa_ai.platform.config.settings import EnvSettings

LAYERS = ("unit", "integration", "e2e", "eval")
ROOT = Path(__file__).resolve().parents[1]
IMAGE = "pgvector/pgvector:pg17"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        parts = Path(str(item.fspath)).parts
        for layer in LAYERS:
            if layer in parts:
                item.add_marker(getattr(pytest.mark, layer))
                break


@pytest.fixture(autouse=True)
def _ignore_developer_dotenv(monkeypatch: pytest.MonkeyPatch) -> None:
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
    `Settings`만 끄면 `settings.llm`이 여전히 개발자 `.env`를 봅니다.
    """
    for cls in _env_settings_classes():
        monkeypatch.setattr(cls, "model_config", cls.model_config | {"env_file": None})


def _env_settings_classes() -> Iterator[type[EnvSettings]]:
    stack = [EnvSettings]
    while stack:
        cls = stack.pop()
        yield cls
        stack.extend(cls.__subclasses__())


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        yield url
        return

    docker = pytest.importorskip("testcontainers.postgres")
    with docker.PostgresContainer(IMAGE, driver="psycopg") as pg:
        yield pg.get_connection_url()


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
