from abc import ABC, abstractmethod
from collections.abc import Sequence

from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.relation_lifecycle import RelationEvent

__all__ = ["RelationLedger"]


class RelationLedger(ABC):
    """한 회의의 관계 이력입니다. 정본은 heymoa-server가 저장합니다(PRO-48 D11).

    이력은 추가만 합니다. 부르는 쪽은 읽은 이력을 접어 현재 상태를 계산합니다.
    """

    @abstractmethod
    async def load_events(self, note_id: Tsid) -> tuple[RelationEvent, ...]: ...

    @abstractmethod
    async def append_events(self, note_id: Tsid, events: Sequence[RelationEvent]) -> None: ...
