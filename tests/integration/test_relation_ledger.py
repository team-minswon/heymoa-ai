"""관계 작업 원장 — 실제 Postgres.

덧붙이기가 읽은 길이로 막히는지, 같은 길이로 동시에 덧붙인 둘 중 하나만 들어가는지가 핵심입니다.
"""

import asyncio
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, text

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.deleted_notes import NoteDeletion
from heymoa.application.interfaces.relations import (
    RelationLedgerConflictError,
    RelationLedgerError,
)
from heymoa.domain.value_objects.relation_lifecycle import (
    Actor,
    RelationEdge,
    RelationEvent,
    RelationEventType,
    RelationStatus,
)
from heymoa.infrastructure.persistence.deleted_notes import PgDeletedNotes
from heymoa.infrastructure.persistence.engine import create_engine as create_async_engine
from heymoa.infrastructure.persistence.engine import create_session_factory
from heymoa.infrastructure.persistence.live.relation_ledger import PgRelationLedger
from tests.factories.policies import BUDGET, POOL

NOTE = parse_tsid("0K9GVJT2C4Q2A")
OTHER = parse_tsid("0K9GVJT2C4Q2B")
EDGE = RelationEdge("0K9GVJT2C4Q31", "0K9GVJT2C4Q32", "supports")

ASSERTED = RelationEvent(RelationEventType.ASSERTED, EDGE, Actor.AI, 1, 2, reason="근거")
REJUDGED = RelationEvent(
    RelationEventType.REJUDGED,
    EDGE,
    Actor.AI,
    2,
    2,
    keep=False,
    origin=RelationEdge("0K9GVJT2C4Q31", "0K9GVJT2C4Q33", "supports"),
)
APPROVED = RelationEvent(RelationEventType.APPROVED, EDGE, Actor.USER, 1, 2)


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
async def ledger(empty: str) -> AsyncIterator[PgRelationLedger]:
    engine = create_async_engine(empty, POOL, BUDGET)
    yield PgRelationLedger(create_session_factory(engine))
    await engine.dispose()


async def test_덧붙인_사건을_순번대로_그대로_읽습니다(ledger: PgRelationLedger) -> None:
    await ledger.append_events(NOTE, 0, [ASSERTED])
    await ledger.append_events(NOTE, 1, [REJUDGED, APPROVED])

    assert await ledger.load_events(NOTE) == (ASSERTED, REJUDGED, APPROVED)


async def test_다른_회의의_사건은_읽지_않습니다(ledger: PgRelationLedger) -> None:
    await ledger.append_events(OTHER, 0, [ASSERTED])

    assert await ledger.load_events(NOTE) == ()


async def test_읽은_길이가_지금_길이와_다르면_충돌입니다(ledger: PgRelationLedger) -> None:
    await ledger.append_events(NOTE, 0, [ASSERTED])

    with pytest.raises(RelationLedgerConflictError):
        await ledger.append_events(NOTE, 0, [APPROVED])


async def test_충돌한_덧붙이기는_아무것도_남기지_않습니다(ledger: PgRelationLedger) -> None:
    await ledger.append_events(NOTE, 0, [ASSERTED])
    with pytest.raises(RelationLedgerConflictError):
        await ledger.append_events(NOTE, 0, [REJUDGED, APPROVED])

    assert await ledger.load_events(NOTE) == (ASSERTED,)


async def test_같은_길이로_동시에_덧붙이면_하나만_들어갑니다(ledger: PgRelationLedger) -> None:
    results = await asyncio.gather(
        *(ledger.append_events(NOTE, 0, [ASSERTED]) for _ in range(4)),
        return_exceptions=True,
    )

    conflicts = [r for r in results if isinstance(r, RelationLedgerConflictError)]
    assert (len(conflicts), await ledger.load_events(NOTE)) == (3, (ASSERTED,))


async def test_빈_묶음은_아무것도_남기지_않고_통과합니다(ledger: PgRelationLedger) -> None:
    await ledger.append_events(NOTE, 0, [ASSERTED])
    await ledger.append_events(NOTE, 1, [])

    assert await ledger.load_events(NOTE) == (ASSERTED,)


async def test_읽은_뒤_이력이_줄었어도_충돌입니다(ledger: PgRelationLedger) -> None:
    """회의가 지워져 이력이 비었는데 앞서 읽은 길이로 쓰면, 빈 순번을 건너뛴 이력이 생깁니다."""
    with pytest.raises(RelationLedgerConflictError):
        await ledger.append_events(NOTE, 1, [APPROVED])


@pytest.mark.parametrize("type_", list(RelationEventType))
async def test_모든_사건_종류가_원장_칸에_들어갑니다(
    ledger: PgRelationLedger, type_: RelationEventType
) -> None:
    actor = Actor.USER if type_.is_human_decision() else Actor.AI
    event = RelationEvent(type_, EDGE, actor, 1, 1)

    await ledger.append_events(NOTE, 0, [event])

    assert await ledger.load_events(NOTE) == (event,)


async def test_칸에_안_들어가는_사건은_원장_오류로_올립니다(ledger: PgRelationLedger) -> None:
    too_long = RelationEdge(EDGE.source, EDGE.target, "x" * 33)

    with pytest.raises(RelationLedgerError):
        await ledger.append_events(
            NOTE, 0, [RelationEvent(RelationEventType.ASSERTED, too_long, Actor.AI, 1, 1)]
        )


async def test_DB에_닿지_못하면_읽기가_원장_오류입니다() -> None:
    engine = create_async_engine("postgresql+psycopg://heymoa:heymoa@127.0.0.1:1/x", POOL, BUDGET)

    with pytest.raises(RelationLedgerError):
        await PgRelationLedger(create_session_factory(engine)).load_events(NOTE)
    await engine.dispose()


@pytest.mark.parametrize(
    "payload",
    ["{}", "null", _FULL_PAYLOAD.replace('"source_revision": 1', '"source_revision": "1"')],
    ids=["키_없음", "null", "revision_문자열"],
)
async def test_payload_가_어긋나면_읽기가_원장_오류입니다(
    ledger: PgRelationLedger, empty: str, payload: str
) -> None:
    _insert_raw(empty, "ASSERTED", payload)

    with pytest.raises(RelationLedgerError):
        await ledger.load_events(NOTE)


async def test_모르는_사건_종류는_읽기가_원장_오류입니다(
    ledger: PgRelationLedger, empty: str
) -> None:
    _insert_raw(empty, "SPLIT", _FULL_PAYLOAD)

    with pytest.raises(RelationLedgerError):
        await ledger.load_events(NOTE)


async def test_지운_회의에_다시_덧붙이면_순번_0부터_씁니다(
    ledger: PgRelationLedger, empty: str
) -> None:
    await ledger.append_events(NOTE, 0, [ASSERTED, APPROVED])
    engine = create_async_engine(empty, POOL, BUDGET)
    await PgDeletedNotes(create_session_factory(engine)).purge(
        NoteDeletion(NOTE, datetime(2026, 10, 1, tzinfo=UTC), None)
    )
    await engine.dispose()

    await ledger.append_events(NOTE, 0, [ASSERTED])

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
    ledger: PgRelationLedger,
) -> None:
    diff = RelationEvent(RelationEventType.DIFF_FOR_REVIEW, EDGE, Actor.AI, 2, 2)
    await ledger.append_events(NOTE, 0, [ASSERTED, APPROVED, diff])

    states = await ledger.load_relation_states(NOTE)

    assert states[EDGE].status is RelationStatus.APPROVED
