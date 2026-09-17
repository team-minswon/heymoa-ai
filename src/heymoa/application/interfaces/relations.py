from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence

from heymoa.application.dto.relations import RelationQuery
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.relation_lifecycle import RelationEvent

__all__ = ["RelationJudge", "RelationJudgeError", "RelationLedger"]


class RelationLedger(ABC):
    """한 회의의 관계 이력입니다. 정본은 heymoa-server가 저장합니다(PRO-48 D11).

    이력은 추가만 합니다. 부르는 쪽은 읽은 이력을 접어 현재 상태를 계산합니다.
    """

    @abstractmethod
    async def load_events(self, note_id: Tsid) -> tuple[RelationEvent, ...]: ...

    @abstractmethod
    async def append_events(self, note_id: Tsid, events: Sequence[RelationEvent]) -> None: ...


class RelationJudgeError(Exception):
    """판정 응답을 관계 답으로 읽지 못했습니다."""


class RelationJudge(ABC):
    @abstractmethod
    async def judge_relations(self, query: RelationQuery) -> Mapping[str, Sequence[int]]:
        """질문 칸(`RelationRule.field`) → 그 질문 안에서 1부터 매긴 후보 번호입니다.

        번호가 후보 범위 안인지는 보장하지 않습니다. 걸러내는 것은 부르는 쪽입니다.

        Raises:
            RelationJudgeError: 응답이 질문 모양이 아닐 때입니다.
        """
