"""멱등성 캐시. 같은 analysisId가 두 번 오면 분석을 다시 돌리지 않는다."""

from collections.abc import AsyncIterator

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from heymoa_ai.domain.entities.analysis import AnalysisResult
from heymoa_ai.infrastructure.store.analysis_result import PgResultStore

RESULT = AnalysisResult(overview="# 개요", action_items="- 배포", insights="")


@pytest.fixture
async def store(migrated: str) -> AsyncIterator[PgResultStore]:
    engine = create_async_engine(migrated)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield PgResultStore(factory)
    await engine.dispose()


async def test_저장한_결과를_그대로_돌려준다(store: PgResultStore) -> None:
    await store.save("01JAAAAAAAAAA", RESULT)

    assert await store.get("01JAAAAAAAAAA") == RESULT


async def test_없는_id는_None이다(store: PgResultStore) -> None:
    assert await store.get("01JZZZZZZZZZZ") is None


async def test_같은_id로_두_번_저장해도_터지지_않는다(store: PgResultStore) -> None:
    """워치독 재요청과 원래 잡이 겹쳐 둘 다 끝나는 경합이 가능하다."""
    second = AnalysisResult(overview="# 다시", action_items="", insights="")

    await store.save("01JBBBBBBBBBB", RESULT)
    await store.save("01JBBBBBBBBBB", second)

    stored = await store.get("01JBBBBBBBBBB")
    assert stored is not None
    assert stored.overview == "# 다시"


async def test_빈_문자열도_그대로_보관된다(store: PgResultStore) -> None:
    await store.save("01JCCCCCCCCCC", AnalysisResult("", "", ""))

    assert await store.get("01JCCCCCCCCCC") == AnalysisResult("", "", "")
