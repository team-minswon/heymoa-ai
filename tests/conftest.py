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
