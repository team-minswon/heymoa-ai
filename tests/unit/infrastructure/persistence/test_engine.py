from heymoa.infrastructure.persistence.database.engine import POOL_RECYCLE_SECONDS, create_engine


def test_pool_recycles_connections_every_30_minutes() -> None:
    engine = create_engine("postgresql+psycopg://heymoa:heymoa@localhost:5432/heymoa_ai")

    assert engine.pool._recycle == POOL_RECYCLE_SECONDS == 1800  # noqa: SLF001
