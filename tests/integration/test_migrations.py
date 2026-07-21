"""마이그레이션이 실제 Postgres에 적용되는가. APP-69의 성공 기준 하나.

`TEST_DATABASE_URL`이 있으면 그걸 쓰고 없으면 컨테이너를 띄운다 —
CI가 service container를 주는 환경과 로컬 docker 양쪽에서 같은 코드가 돈다.
"""

import os
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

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


def test_마이그레이션이_적용되고_pgvector가_설치된다(database_url: str) -> None:
    result = subprocess.run(
        ["uv", "run", "alembic", "upgrade", "head"],
        cwd=ROOT,
        env={**os.environ, "DATABASE_URL": database_url},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr

    engine = create_engine(database_url)
    with engine.connect() as conn:
        installed = conn.execute(
            text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
        ).scalar()
        version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
    engine.dispose()

    assert installed == 1
    assert version == "0001"


def test_checkpoint_테이블은_alembic이_만들지_않는다(database_url: str) -> None:
    """LangGraph가 자기 마이그레이션으로 만든다 — Alembic이 건드리면 시스템이 둘이 된다."""
    engine = create_engine(database_url)
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT tablename FROM pg_tables WHERE tablename LIKE 'checkpoint%'")
        ).fetchall()
    engine.dispose()

    assert rows == []
