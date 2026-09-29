"""pgvector 연동이 SQLAlchemy 비동기 세션까지 실제로 이어지는지.

드라이버(psycopg3) → 비동기 엔진 → pgvector 타입까지 한 줄로 꿰어 봅니다.
어느 한 겹이 빠지면 여기서 터집니다.
"""

import pytest
from pgvector.sqlalchemy import Vector
from sqlalchemy import Column, Integer, MetaData, Table, select, text

from heymoa.infrastructure.persistence.engine import (
    create_engine as create_async_engine,
)
from heymoa.infrastructure.persistence.engine import create_session_factory
from tests.factories.policies import BUDGET, POOL


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.mark.anyio
async def test_비동기_세션이_pgvector_값을_왕복시킨다(migrated: str) -> None:
    engine = create_async_engine(migrated, POOL, BUDGET)
    metadata = MetaData()
    embeddings = Table(
        "test_embeddings",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("embedding", Vector(3)),
    )

    try:
        async with engine.begin() as conn:
            await conn.run_sync(metadata.create_all)

        factory = create_session_factory(engine)
        async with factory() as session:
            await session.execute(embeddings.insert().values(id=1, embedding=[1.0, 2.0, 3.0]))
            await session.commit()
            stored = (await session.execute(select(embeddings.c.embedding))).scalar_one()

        assert list(stored) == [1.0, 2.0, 3.0]

        # 유사도 연산자까지 살아 있어야 검색(APP-78)이 가능합니다
        async with factory() as session:
            distance = await session.scalar(text("SELECT '[1,2,3]'::vector <-> '[1,2,4]'::vector"))
        assert distance == pytest.approx(1.0)
    finally:
        async with engine.begin() as conn:
            await conn.run_sync(metadata.drop_all)
        await engine.dispose()


@pytest.mark.anyio
async def test_엔진_생성은_커넥션을_열지_않는다() -> None:
    """DB가 죽어 있어도 앱은 뜹니다. 기동이 DB 상태에 묶이면 배포 순서가 꼬입니다."""
    engine = create_async_engine("postgresql+psycopg://nobody@127.0.0.1:1/none", POOL, BUDGET)
    await engine.dispose()
