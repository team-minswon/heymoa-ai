"""표준 단위 기록 — 실제 Postgres.

**같은 구간을 두 번 적어도 행이 한 벌인가가 본론입니다.** apply 재전송과 복구가 실제로
그 경로이고, 두 벌이 들어가면 검색이 같은 말을 두 번 냅니다.
"""

from collections.abc import AsyncIterator, Iterator

import pytest
from sqlalchemy import create_engine, text

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.transcript_units import BatchUnit
from heymoa.domain.value_objects.transcript_chunk import TranscriptChunk
from heymoa.infrastructure.persistence.engine import create_engine as create_async_engine
from heymoa.infrastructure.persistence.engine import create_session_factory
from heymoa.infrastructure.persistence.search import PgTranscriptIndex, PgTranscriptUnits

NOTE = parse_tsid("0K9GVJT2C4Q2A")


class _FixedEmbeddings:
    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[0.1] * 1536 for _ in texts]

    async def aembed_query(self, text: str) -> list[float]:
        return [0.1] * 1536


SEGMENT = parse_tsid("0K9GVJT2C4Q2C")


def _unit(
    text_body: str = "금요일에 배포합니다", *, from_sequence: int = 1, to_sequence: int = 2
) -> BatchUnit:
    return BatchUnit(
        note_id=NOTE,
        run_key="0K9GVJT2C4Q2B",
        from_sequence=from_sequence,
        to_sequence=to_sequence,
        segment_ids=(SEGMENT,),
        text=text_body,
    )


async def _covered(url: str) -> bool:
    engine = create_async_engine(url)
    index = PgTranscriptIndex(create_session_factory(engine), _FixedEmbeddings())
    try:
        return await index.covered_by_live(str(NOTE))
    finally:
        await engine.dispose()


@pytest.fixture
def empty(schema: str) -> Iterator[str]:
    engine = create_engine(schema)
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE transcript_units"))
    engine.dispose()
    yield schema


@pytest.fixture
async def units(empty: str) -> AsyncIterator[PgTranscriptUnits]:
    engine = create_async_engine(empty)
    yield PgTranscriptUnits(create_session_factory(engine))
    await engine.dispose()


async def test_배치를_임베딩_없이_먼저_세웁니다(units: PgTranscriptUnits, empty: str) -> None:
    await units.record_batch(_unit())

    engine = create_engine(empty)
    with engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT note_id, kind, segment_ids, from_sequence, to_sequence, text,"
                " embedding IS NULL, metadata->>'run_key' FROM transcript_units"
            )
        ).one()
    engine.dispose()

    assert tuple(row) == (
        str(NOTE),
        "BATCH",
        [str(SEGMENT)],
        1,
        2,
        "금요일에 배포합니다",
        True,
        "0K9GVJT2C4Q2B",
    )


async def test_같은_구간을_두_번_적어도_행은_한_벌입니다(
    units: PgTranscriptUnits, empty: str
) -> None:
    await units.record_batch(_unit())
    await units.record_batch(_unit("다시 보낸 같은 구간"))

    engine = create_engine(empty)
    with engine.connect() as conn:
        texts = conn.execute(text("SELECT text FROM transcript_units")).scalars().all()
    engine.dispose()

    assert texts == ["금요일에 배포합니다"]


async def test_커터가_실시간_단위를_안_지웁니다(units: PgTranscriptUnits, empty: str) -> None:
    """**`kind` 를 안 걸고 지우면 그 회의의 전사가 검색에서 통째로 사라집니다.**"""
    await units.record_batch(_unit())
    engine = create_async_engine(empty)
    index = PgTranscriptIndex(create_session_factory(engine), _FixedEmbeddings())

    await index.reindex(str(NOTE), (TranscriptChunk(index=0, text="새 조각", start_ms=0),))
    await engine.dispose()

    sync = create_engine(empty)
    with sync.connect() as conn:
        kinds = (
            conn.execute(text("SELECT kind FROM transcript_units ORDER BY kind")).scalars().all()
        )
    sync.dispose()

    assert kinds == ["BATCH", "CHUNK"]


async def test_배치가_전사를_빈틈없이_덮으면_커터를_건너뜁니다(
    units: PgTranscriptUnits, empty: str
) -> None:
    await units.record_batch(_unit(from_sequence=1, to_sequence=2))
    await units.record_batch(_unit("이어지는 구간", from_sequence=3, to_sequence=5))

    assert await _covered(empty) is True


async def test_구멍이_있으면_커터가_전량을_다시_자릅니다(
    units: PgTranscriptUnits, empty: str
) -> None:
    """**복구 경로로 끝난 배치가 이 구멍을 냅니다.**

    `recover` 에는 snapshot 이 없어 단위 행이 안 남습니다. '한 건이라도 있으면 스킵' 이면
    그 구간만 검색에서 사라지는데, 아무도 그것을 못 봅니다. 구멍이 있으면 커터가 전량을
    덮으므로 중복도 공백도 없습니다.
    """
    await units.record_batch(_unit(from_sequence=1, to_sequence=2))
    await units.record_batch(_unit("건너뛴 뒤 구간", from_sequence=4, to_sequence=5))

    assert await _covered(empty) is False


async def test_첫_구간이_1에서_시작하지_않으면_커터가_돕니다(
    units: PgTranscriptUnits, empty: str
) -> None:
    """앞이 비었으면 회의 앞부분이 통째로 색인 밖입니다."""
    await units.record_batch(_unit(from_sequence=2, to_sequence=5))

    assert await _covered(empty) is False


async def test_구간이_겹쳐도_커터가_돕니다(units: PgTranscriptUnits, empty: str) -> None:
    """겹침을 덮은 것으로 세면 그만큼의 구멍이 상쇄돼 안 보입니다."""
    await units.record_batch(_unit(from_sequence=1, to_sequence=3))
    await units.record_batch(_unit("겹치는 구간", from_sequence=3, to_sequence=5))

    assert await _covered(empty) is False


async def test_CHUNK_행만_있으면_커터가_돌아야_합니다(empty: str) -> None:
    """**스킵 오판이 검색 구멍입니다.** 커터가 만든 행을 실시간 단위로 세면 안 됩니다."""
    engine = create_async_engine(empty)
    index = PgTranscriptIndex(create_session_factory(engine), _FixedEmbeddings())
    await index.reindex(str(NOTE), (TranscriptChunk(index=0, text="조각", start_ms=0),))
    await engine.dispose()

    assert await _covered(empty) is False
