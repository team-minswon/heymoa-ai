"""멱등성 캐시. 같은 analysisId가 다시 와도 분석을 처음부터 하지 않습니다."""

from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from heymoa.infrastructure.persistence.analysis_archive import LEGACY_COLUMNS
from heymoa.infrastructure.persistence.analysis_archive import PgAnalysisArchive as PgResultStore
from tests.factories.transcripts import RESULT, items, result


@pytest.fixture
async def store(migrated: str) -> AsyncIterator[PgResultStore]:
    engine = create_async_engine(migrated)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield PgResultStore(factory)
    await engine.dispose()


async def test_저장한_결과가_그대로_돌아온다(store: PgResultStore) -> None:
    await store.save_result("01JAAAAAAAAAA", RESULT)

    assert await store.load_result("01JAAAAAAAAAA") == RESULT


async def test_없는_id는_None이다(store: PgResultStore) -> None:
    assert await store.load_result("01JZZZZZZZZZZ") is None


async def test_같은_id로_다시_저장해도_터지지_않는다(store: PgResultStore) -> None:
    """server가 다시 보낸 요청과 원래 요청이 겹쳐 둘 다 끝날 수 있습니다."""
    second = result(overview=items("다시 분석했다."))

    await store.save_result("01JBBBBBBBBBB", RESULT)
    await store.save_result("01JBBBBBBBBBB", second)

    stored = await store.load_result("01JBBBBBBBBBB")
    assert stored is not None
    assert stored.sections["overview"] == items("다시 분석했다.")
    assert "action_items" not in stored.sections, "안 준 섹션은 없는 것입니다"


async def test_빈_섹션도_그대로_보관된다(store: PgResultStore) -> None:
    empty = result(overview=())

    await store.save_result("01JCCCCCCCCCC", empty)

    assert await store.load_result("01JCCCCCCCCCC") == empty


async def test_옛_모양_행은_보관분이_없는_것으로_본다(migrated: str, store: PgResultStore) -> None:
    """섹션이 문자열이던 시절의 행입니다. 그대로 넣으면 항목을 기대하는 callback wire로
    dict가 흘러가서, 워치독 재요청의 복구 경로가 터집니다."""
    engine = create_async_engine(migrated)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO analysis_results "
                "(analysis_id, sections, overview, action_items, insights) "
                "VALUES (:id, CAST(:sections AS jsonb), '', '', '')"
            ),
            {"id": "01JEEEEEEEEEE", "sections": '{"overview": "markdown 덩어리"}'},
        )
    await engine.dispose()

    assert await store.load_result("01JEEEEEEEEEE") is None


@pytest.mark.parametrize(("column", "key"), LEGACY_COLUMNS.items())
async def test_옛_칼럼에도_같이_쓴다(
    migrated: str, store: PgResultStore, column: str, key: str
) -> None:
    """**되돌린 앱이 읽는 자리입니다.**

    `deploy.sh`는 헬스체크가 실패하면 앱만 되돌리고 마이그레이션은 둡니다. 여기 안 쓰면
    되살아난 옛 앱이 빈 문자열을 "끝난 결과"로 읽고 빈 분석을 callback으로 보냅니다.
    옛 앱이 읽던 모양이 markdown 목록이라 항목을 그 모양으로 폅니다.
    """
    await store.save_result("01JDDDDDDDDDD", RESULT)

    engine = create_async_engine(migrated)
    async with engine.connect() as conn:
        stored = await conn.scalar(
            text(f"SELECT {column} FROM analysis_results WHERE analysis_id = :id"),  # noqa: S608
            {"id": "01JDDDDDDDDDD"},
        )
    await engine.dispose()

    assert stored == "\n".join(f"- {item.content}" for item in RESULT.sections[key])
