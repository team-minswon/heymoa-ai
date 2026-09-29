from collections.abc import AsyncGenerator

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from heymoa.infrastructure.persistence.engine import create_engine
from tests.factories.policies import BUDGET, POOL


@pytest.fixture
async def engine(schema: str) -> AsyncGenerator[AsyncEngine]:
    made = create_engine(schema, POOL, BUDGET)
    yield made
    await made.dispose()


@pytest.fixture
async def peer_engine(schema: str) -> AsyncGenerator[AsyncEngine]:
    made = create_engine(schema, POOL, BUDGET)
    yield made
    await made.dispose()
