"""멱등성 캐시. 같은 analysisId가 다시 와도 분석을 처음부터 하지 않습니다."""

from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from heymoa.domain.entities.analysis import AnalysisResult
from heymoa.infrastructure.persistence.analysis_archive import LEGACY_COLUMNS
from heymoa.infrastructure.persistence.analysis_archive import PgAnalysisArchive as PgResultStore

RESULT = AnalysisResult(
    sections={
        "overview": "이번 회의는 배포 개선을 다뤘다.",
        "action_items": "- 민수: 배포 스크립트 수정\n- 문서 갱신",
        "insights": "- 배포가 수동이다",
    }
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
    second = AnalysisResult(sections={"overview": "다시 분석했다."})

    await store.save("01JBBBBBBBBBB", RESULT)
    await store.save("01JBBBBBBBBBB", second)

    stored = await store.get("01JBBBBBBBBBB")
    assert stored is not None
    assert stored.sections["overview"] == "다시 분석했다."
    assert "action_items" not in stored.sections, "안 준 섹션은 없는 것입니다"


async def test_빈_문자열도_그대로_보관된다(store: PgResultStore) -> None:
    empty = AnalysisResult(sections={"overview": ""})

    await store.save("01JCCCCCCCCCC", empty)

    assert await store.get("01JCCCCCCCCCC") == empty


@pytest.mark.parametrize("column", LEGACY_COLUMNS)
async def test_옛_칼럼에도_같이_쓴다(migrated: str, store: PgResultStore, column: str) -> None:
    """**되돌린 앱이 읽는 자리입니다.**

    `deploy.sh`는 헬스체크가 실패하면 앱만 되돌리고 마이그레이션은 둡니다. 여기 안 쓰면
    되살아난 옛 앱이 빈 문자열을 "끝난 결과"로 읽고 빈 분석을 callback으로 보냅니다.
    """
    await store.save("01JDDDDDDDDDD", RESULT)

    engine = create_async_engine(migrated)
    async with engine.connect() as conn:
        stored = await conn.scalar(
            text(f"SELECT {column} FROM analysis_results WHERE analysis_id = :id"),  # noqa: S608
            {"id": "01JDDDDDDDDDD"},
        )
    await engine.dispose()

    assert stored == RESULT.sections[column]
