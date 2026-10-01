"""관계 작업 원장 — 실제 Postgres.

덧붙이기가 읽은 길이로 막히는지, 같은 길이로 동시에 덧붙인 둘 중 하나만 들어가는지가 핵심입니다.
"""

import asyncio
from collections.abc import AsyncIterator, Iterator

import pytest
from sqlalchemy import create_engine, text

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.relations import RelationLedgerConflictError
from heymoa.domain.value_objects.relation_lifecycle import (
    Actor,
    RelationEdge,
    RelationEvent,
    RelationEventType,
)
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


def _truncate(url: str) -> None:
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE relation_events"))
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

