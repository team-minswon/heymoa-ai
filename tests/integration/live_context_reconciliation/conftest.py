from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from heymoa.infrastructure.persistence.engine import create_engine, create_session_factory
from heymoa.infrastructure.persistence.live_context import PgLiveProgressRepository
from tests.factories.policies import POOL

RepositoryFixture = tuple[PgLiveProgressRepository, async_sessionmaker[AsyncSession]]


@pytest.fixture
async def repository(migrated: str) -> AsyncIterator[RepositoryFixture]:
    engine = create_engine(migrated, POOL)
    async with engine.begin() as connection:
        await connection.execute(text("TRUNCATE live_context_attempts, live_context_progress"))
    factory = create_session_factory(engine)
    yield PgLiveProgressRepository(factory), factory
    async with engine.begin() as connection:
        await connection.execute(text("TRUNCATE live_context_attempts, live_context_progress"))
    await engine.dispose()


@pytest.fixture
async def rollback_probe(repository: RepositoryFixture) -> AsyncIterator[RepositoryFixture]:
    _, factory = repository
    async with factory() as session, session.begin():
        await session.execute(
            text(
                "CREATE FUNCTION reject_reconcile_progress() RETURNS trigger "
                "LANGUAGE plpgsql AS $$ BEGIN "
                "RAISE EXCEPTION 'progress update rejected'; END $$"
            )
        )
        await session.execute(
            text(
                "CREATE TRIGGER reject_reconcile_progress BEFORE UPDATE "
                "ON live_context_progress FOR EACH ROW "
                "EXECUTE FUNCTION reject_reconcile_progress()"
            )
        )
    yield repository
    async with factory() as session, session.begin():
        await session.execute(
            text("DROP TRIGGER IF EXISTS reject_reconcile_progress ON live_context_progress")
        )
        await session.execute(text("DROP FUNCTION IF EXISTS reject_reconcile_progress()"))
