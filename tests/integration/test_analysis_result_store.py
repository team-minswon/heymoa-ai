"""멱등성 캐시. 같은 analysisId가 다시 와도 분석을 처음부터 하지 않습니다."""

from collections.abc import AsyncIterator

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from heymoa_ai.domain.entities.analysis import AnalysisResult
from heymoa_ai.infrastructure.store.analysis_result import PgResultStore

RESULT = AnalysisResult(
    overview="이번 회의는 배포 개선을 다뤘다.",
    action_items="- 민수: 배포 스크립트 수정\n- 문서 갱신",
    insights="- 배포가 수동이다",
)


@pytest.fixture
async def store(migrated: str) -> AsyncIterator[PgResultStore]:
    engine = create_async_engine(migrated)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield PgResultStore(factory)
    await engine.dispose()


async def test_저장한_결과가_그대로_돌아온다(store: PgResultStore) -> None:
    await store.save("01JAAAAAAAAAA", RESULT)

    assert await store.get("01JAAAAAAAAAA") == RESULT


async def test_없는_id는_None이다(store: PgResultStore) -> None:
    assert await store.get("01JZZZZZZZZZZ") is None


async def test_같은_id로_다시_저장해도_터지지_않는다(store: PgResultStore) -> None:
    """server가 다시 보낸 요청과 원래 요청이 겹쳐 둘 다 끝날 수 있습니다."""
    second = AnalysisResult(overview="다시 분석했다.")

    await store.save("01JBBBBBBBBBB", RESULT)
    await store.save("01JBBBBBBBBBB", second)

    stored = await store.get("01JBBBBBBBBBB")
    assert stored is not None
    assert stored.overview == "다시 분석했다."
    assert stored.action_items == ""


async def test_빈_문자열도_그대로_보관된다(store: PgResultStore) -> None:
    empty = AnalysisResult(overview="")

    await store.save("01JCCCCCCCCCC", empty)

    assert await store.get("01JCCCCCCCCCC") == empty
