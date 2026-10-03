"""관계 작업 원장 — 실제 Postgres.

덧붙이기가 읽은 길이로 막히는지, 같은 길이로 동시에 덧붙인 둘 중 하나만 들어가는지가 핵심입니다.
"""

import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, text

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.deleted_notes import NoteDeletionDto
from heymoa.application.interfaces.relations import (
    RelationLedgerConflictError,
    RelationLedgerError,
)
from heymoa.domain.value_objects.relation_lifecycle import (
    Actor,
    RelationEdgeVo,
    RelationEventType,
    RelationEventVo,
    RelationStatus,
)
from heymoa.infrastructure.persistence.deleted_note_dao import DeletedNoteDao
from heymoa.infrastructure.persistence.live.relation_event_dao import RelationEventDao
from tests.doubles.database import database_for

NOTE = parse_tsid("0K9GVJT2C4Q2A")
OTHER = parse_tsid("0K9GVJT2C4Q2B")
EDGE = RelationEdgeVo("0K9GVJT2C4Q31", "0K9GVJT2C4Q32", "supports")

ASSERTED = RelationEventVo(RelationEventType.ASSERTED, EDGE, Actor.AI, 1, 2, reason="근거")
REJUDGED = RelationEventVo(
    RelationEventType.REJUDGED,
    EDGE,
    Actor.AI,
    2,
    2,
    keep=False,
    origin=RelationEdgeVo("0K9GVJT2C4Q31", "0K9GVJT2C4Q33", "supports"),
)
APPROVED = RelationEventVo(RelationEventType.APPROVED, EDGE, Actor.USER, 1, 2)


def _insert_raw(url: str, type_: str, payload: str) -> None:
    """원장 어댑터를 거치지 않고 행을 넣습니다. 다른 판의 코드가 남긴 행을 흉내 냅니다."""
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO relation_events"
                " (note_id, seq, type, source_proposal_id, target_proposal_id, kind, actor, payload)"
                " VALUES (:n, 0, :t, :s, :g, 'supports', 'AI', CAST(:p AS jsonb))"
            ),
            {"n": str(NOTE), "t": type_, "s": EDGE.source, "g": EDGE.target, "p": payload},
        )
    engine.dispose()


_FULL_PAYLOAD = (
    '{"source_revision": 1, "target_revision": 1, "reason": "", "keep": true,'
    ' "origin_source_proposal_id": null, "origin_target_proposal_id": null, "origin_kind": null}'
)


def _truncate(url: str) -> None:
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE relation_events, deleted_notes"))
    engine.dispose()


@pytest.fixture
def empty(schema: str) -> Iterator[str]:
    _truncate(schema)
    yield schema
    _truncate(schema)


@pytest.fixture
def ledger(empty: str) -> Iterator[RelationEventDao]:
    database = database_for(empty)
    yield RelationEventDao(database)
    database.engine.dispose()


async def test_덧붙인_사건을_순번대로_그대로_읽습니다(ledger: RelationEventDao) -> None:
    await ledger.save_all(NOTE, 0, [ASSERTED])
    await ledger.save_all(NOTE, 1, [REJUDGED, APPROVED])

    assert await ledger.find_all_by_note_id(NOTE) == (ASSERTED, REJUDGED, APPROVED)


async def test_다른_회의의_사건은_읽지_않습니다(ledger: RelationEventDao) -> None:
    await ledger.save_all(OTHER, 0, [ASSERTED])

    assert await ledger.find_all_by_note_id(NOTE) == ()


async def test_읽은_길이가_지금_길이와_다르면_충돌입니다(ledger: RelationEventDao) -> None:
    await ledger.save_all(NOTE, 0, [ASSERTED])

    with pytest.raises(RelationLedgerConflictError):
        await ledger.save_all(NOTE, 0, [APPROVED])


async def test_충돌한_덧붙이기는_아무것도_남기지_않습니다(ledger: RelationEventDao) -> None:
    await ledger.save_all(NOTE, 0, [ASSERTED])
    with pytest.raises(RelationLedgerConflictError):
        await ledger.save_all(NOTE, 0, [REJUDGED, APPROVED])

    assert await ledger.find_all_by_note_id(NOTE) == (ASSERTED,)


async def test_같은_길이로_동시에_덧붙이면_하나만_들어갑니다(ledger: RelationEventDao) -> None:
    results = await asyncio.gather(
        *(ledger.save_all(NOTE, 0, [ASSERTED]) for _ in range(4)),
        return_exceptions=True,
    )

    conflicts = [r for r in results if isinstance(r, RelationLedgerConflictError)]
    assert (len(conflicts), await ledger.find_all_by_note_id(NOTE)) == (3, (ASSERTED,))


async def test_빈_묶음은_아무것도_남기지_않고_통과합니다(ledger: RelationEventDao) -> None:
    await ledger.save_all(NOTE, 0, [ASSERTED])
    await ledger.save_all(NOTE, 1, [])

    assert await ledger.find_all_by_note_id(NOTE) == (ASSERTED,)


async def test_읽은_뒤_이력이_줄었어도_충돌입니다(ledger: RelationEventDao) -> None:
    """회의가 지워져 이력이 비었는데 앞서 읽은 길이로 쓰면, 빈 순번을 건너뛴 이력이 생깁니다."""
    with pytest.raises(RelationLedgerConflictError):
        await ledger.save_all(NOTE, 1, [APPROVED])


@pytest.mark.parametrize("type_", list(RelationEventType))
async def test_모든_사건_종류가_원장_칸에_들어갑니다(
    ledger: RelationEventDao, type_: RelationEventType
) -> None:
    actor = Actor.USER if type_.is_human_decision() else Actor.AI
    event = RelationEventVo(type_, EDGE, actor, 1, 1)

    await ledger.save_all(NOTE, 0, [event])

    assert await ledger.find_all_by_note_id(NOTE) == (event,)


async def test_칸에_안_들어가는_사건은_원장_오류로_올립니다(ledger: RelationEventDao) -> None:
    too_long = RelationEdgeVo(EDGE.source, EDGE.target, "x" * 33)

    with pytest.raises(RelationLedgerError):
        await ledger.save_all(
            NOTE, 0, [RelationEventVo(RelationEventType.ASSERTED, too_long, Actor.AI, 1, 1)]
        )


async def test_DB에_닿지_못하면_읽기가_원장_오류입니다() -> None:
    database = database_for("postgresql+psycopg://heymoa:heymoa@127.0.0.1:1/x")

    with pytest.raises(RelationLedgerError):
        await RelationEventDao(database).find_all_by_note_id(NOTE)
    database.engine.dispose()


@pytest.mark.parametrize(
    "payload",
    ["{}", "null", _FULL_PAYLOAD.replace('"source_revision": 1', '"source_revision": "1"')],
    ids=["키_없음", "null", "revision_문자열"],
)
async def test_payload_가_어긋나면_읽기가_원장_오류입니다(
    ledger: RelationEventDao, empty: str, payload: str
) -> None:
    _insert_raw(empty, "ASSERTED", payload)

    with pytest.raises(RelationLedgerError):
        await ledger.find_all_by_note_id(NOTE)


async def test_모르는_사건_종류는_읽기가_원장_오류입니다(
    ledger: RelationEventDao, empty: str
) -> None:
    _insert_raw(empty, "SPLIT", _FULL_PAYLOAD)

    with pytest.raises(RelationLedgerError):
        await ledger.find_all_by_note_id(NOTE)


async def test_지운_회의에_다시_덧붙이면_순번_0부터_씁니다(
    ledger: RelationEventDao, empty: str
) -> None:
    await ledger.save_all(NOTE, 0, [ASSERTED, APPROVED])
    database = database_for(empty)
    await DeletedNoteDao(database).delete_by_note(
        NoteDeletionDto(NOTE, datetime(2026, 10, 1, tzinfo=UTC), None)
    )
    database.engine.dispose()

    await ledger.save_all(NOTE, 0, [ASSERTED])

    assert _seqs(empty) == [0]


def _seqs(url: str) -> list[int]:
    engine = create_engine(url)
    with engine.begin() as conn:
        seqs = conn.execute(
            text("SELECT seq FROM relation_events WHERE note_id = :n ORDER BY seq"),
            {"n": str(NOTE)},
        ).scalars()
        result = list(seqs)
    engine.dispose()
    return result


async def test_사람이_승인한_관계는_AI_차이_기록이_와도_승인으로_읽힙니다(
    ledger: RelationEventDao,
) -> None:
    diff = RelationEventVo(RelationEventType.DIFF_FOR_REVIEW, EDGE, Actor.AI, 2, 2)
    await ledger.save_all(NOTE, 0, [ASSERTED, APPROVED, diff])

    states = await ledger.find_states_by_note_id(NOTE)

    assert states[EDGE].status is RelationStatus.APPROVED
