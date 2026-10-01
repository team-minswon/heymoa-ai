"""회의 뒤 분석이 읽는 관계 상태는 원장의 사건을 접은 결과입니다."""

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.domain.value_objects.relation_lifecycle import (
    Actor,
    RelationEdge,
    RelationEvent,
    RelationEventType,
    RelationStatus,
)
from tests.doubles.relations import FakeRelationLedger

EDGE = RelationEdge("0K9GVJT2C4Q31", "0K9GVJT2C4Q32", "supports")


async def test_사람이_승인한_관계는_승인_상태로_읽힙니다() -> None:
    ledger = FakeRelationLedger(
        [
            RelationEvent(RelationEventType.ASSERTED, EDGE, Actor.AI, 1, 1),
            RelationEvent(RelationEventType.APPROVED, EDGE, Actor.USER, 1, 1),
        ]
    )

    states = await ledger.load_relation_states(parse_tsid("0K9GVJT2C4Q2A"))

    assert states[EDGE].status is RelationStatus.APPROVED
