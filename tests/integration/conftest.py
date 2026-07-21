"""통합 테스트용 Postgres — 마이그레이션까지 끝난 상태로 준다.

`TEST_DATABASE_URL`이 있으면 그걸 쓰고 없으면 컨테이너를 띄운다 —
CI가 service container를 주는 환경과 로컬 docker 양쪽에서 같은 코드가 돈다.
"""

import os
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
IMAGE = "pgvector/pgvector:pg17"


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
def migrated(database_url: str) -> str:
    """스키마를 세운다. 테스트 순서에 기대지 않도록 fixture로 올렸다."""
    result = subprocess.run(
        ["uv", "run", "alembic", "upgrade", "head"],
        cwd=ROOT,
        env={**os.environ, "DATABASE_URL": database_url},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return database_url
