"""관계 이력의 메모리 대역입니다. 정해 둔 사건만 서버처럼 사유를 붙여 거절합니다."""

from collections.abc import Mapping, Sequence

from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.relations import RelationEventRepository
from heymoa.domain.value_objects.language import Language
from heymoa.domain.value_objects.relations.lifecycle import RelationEventVo

__all__ = ["FakeRelationLedger"]


class FakeRelationLedger(RelationEventRepository):
    def __init__(
        self,
        events: Sequence[RelationEventVo] = (),
        rejected: Mapping[RelationEventVo, str] | None = None,
    ) -> None:
        self.events = list(events)
        self.cycle_keys: list[Tsid] = []
        self.languages: list[Language] = []
        self._rejected = rejected or {}

    async def find_all_by_note_id(self, note_id: Tsid) -> tuple[RelationEventVo, ...]:
        return tuple(self.events)

    async def save_all(
        self,
        note_id: Tsid,
        cycle_key: Tsid,
        events: Sequence[RelationEventVo],
        language: Language,
    ) -> tuple[str | None, ...]:
        self.cycle_keys.append(cycle_key)
        self.languages.append(language)
        self.events += [event for event in events if event not in self._rejected]
        return tuple(self._rejected.get(event) for event in events)
