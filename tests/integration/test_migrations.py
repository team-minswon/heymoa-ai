"""마이그레이션이 실제 Postgres에 적용되는가. APP-69의 성공 기준 하나."""

from sqlalchemy import create_engine, text


def test_마이그레이션이_적용되고_pgvector가_설치된다(migrated: str) -> None:
    engine = create_engine(migrated)
    with engine.connect() as conn:
        installed = conn.execute(
            text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
        ).scalar()
        version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
    engine.dispose()

    assert installed == 1
    assert version == "0001"


def test_checkpoint_테이블은_alembic이_만들지_않는다(migrated: str) -> None:
    """LangGraph가 자기 마이그레이션으로 만든다 — Alembic이 건드리면 시스템이 둘이 된다."""
    engine = create_engine(migrated)
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT tablename FROM pg_tables WHERE tablename LIKE 'checkpoint%'")
        ).fetchall()
    engine.dispose()

    assert rows == []
