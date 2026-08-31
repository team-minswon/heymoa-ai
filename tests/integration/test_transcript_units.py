"""표준 단위 기록 — 실제 Postgres.

**같은 구간을 두 번 적어도 행이 한 벌인가가 본론입니다.** apply 재전송과 복구가 실제로
그 경로이고, 두 벌이 들어가면 검색이 같은 말을 두 번 냅니다.
"""

from collections.abc import AsyncIterator, Iterator

import pytest
from sqlalchemy import create_engine, text

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.transcript_units import BatchUnit
from heymoa.infrastructure.persistence.engine import create_engine as create_async_engine
from heymoa.infrastructure.persistence.engine import create_session_factory
from heymoa.infrastructure.persistence.search import PgTranscriptUnits

NOTE = parse_tsid("0K9GVJT2C4Q2A")
SEGMENT = parse_tsid("0K9GVJT2C4Q2C")


def _unit(text_body: str = "금요일에 배포합니다") -> BatchUnit:
    return BatchUnit(
        note_id=NOTE,
        run_key="0K9GVJT2C4Q2B",
        from_sequence=1,
        to_sequence=2,
        segment_ids=(SEGMENT,),
        text=text_body,
    )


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
