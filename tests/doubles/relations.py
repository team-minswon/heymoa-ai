"""관계 이력의 메모리 대역입니다. 읽은 길이가 다르면 서버처럼 충돌로 거절합니다."""

from collections.abc import Sequence

from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.relations import (
    RelationEventRepository,
    RelationLedgerConflictError,
)
from heymoa.domain.value_objects.relation_lifecycle import RelationEventVo

__all__ = ["FakeRelationLedger"]


class FakeRelationLedger(RelationEventRepository):
    def __init__(self, events: Sequence[RelationEventVo] = ()) -> None:
        self.events = list(events)
        self.appends = 0

    async def find_all_by_note_id(self, note_id: Tsid) -> tuple[RelationEventVo, ...]:
        return tuple(self.events)

    async def save_all(
        self, note_id: Tsid, expected_length: int, events: Sequence[RelationEventVo]
    ) -> None:
        if expected_length != len(self.events):
            raise RelationLedgerConflictError
        self.appends += 1
        self.events += events
