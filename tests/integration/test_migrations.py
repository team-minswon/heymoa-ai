"""마이그레이션이 실제 Postgres에 적용되는가. APP-69의 성공 기준 하나."""

import os
import subprocess
from pathlib import Path

from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[2]

LATEST_REVISION = "0002"
"""마이그레이션을 더하면 여기도 올립니다. 하드코딩이 의도입니다.
"head까지 갔다"만 보면 마이그레이션이 하나 빠져도 통과합니다."""


def test_마이그레이션이_적용되고_pgvector가_설치된다(migrated: str) -> None:
    engine = create_engine(migrated)
    with engine.connect() as conn:
        installed = conn.execute(
            text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
        ).scalar()
        version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
    engine.dispose()

    assert installed == 1
    assert version == LATEST_REVISION


def test_checkpoint_테이블은_alembic이_만들지_않는다(migrated: str) -> None:
    """LangGraph가 자기 마이그레이션으로 만듭니다. Alembic이 건드리면 시스템이 둘이 됩니다."""
    engine = create_engine(migrated)
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT tablename FROM pg_tables WHERE tablename LIKE 'checkpoint%'")
        ).fetchall()
    engine.dispose()

    assert rows == []


def test_비밀번호에_퍼센트가_있어도_마이그레이션이_뜬다() -> None:
    """URL을 alembic config에 넣으면 ConfigParser가 %를 문법으로 읽어서 터집니다.

    생성된 비밀번호에 %가 들어가면 배포가 죽는 경로입니다. DB 연결까지 갈 필요는 없습니다.
    인터폴레이션 에러는 접속 시도 전에 납니다.
    """
    result = subprocess.run(
        ["uv", "run", "alembic", "upgrade", "head"],
        cwd=ROOT,
        env={
            **os.environ,
            "DATABASE_URL": "postgresql+psycopg://u:pa%40ss@127.0.0.1:1/db",
        },
        capture_output=True,
        text=True,
    )

    assert "interpolation" not in result.stderr.lower(), result.stderr
