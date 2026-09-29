from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence

from heymoa.application.dto.relations import RelationQuery
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.relation_lifecycle import RelationEvent

__all__ = [
    "RelationArrivals",
    "RelationJudge",
    "RelationJudgeError",
    "RelationLedger",
    "RelationLedgerConflictError",
    "RelationLedgerError",
]


class RelationLedger(ABC):
    """한 회의의 관계 이력입니다. 정본은 heymoa-server가 저장합니다(PRO-48 D11).

    이력은 추가만 합니다. 부르는 쪽은 읽은 이력을 접어 현재 상태를 계산합니다.
    """

    @abstractmethod
    async def load_events(self, note_id: Tsid) -> tuple[RelationEvent, ...]: ...

    @abstractmethod
    async def append_events(
        self, note_id: Tsid, expected_length: int, events: Sequence[RelationEvent]
    ) -> None:
        """사건 묶음을 전부 덧붙이거나 하나도 덧붙이지 않습니다.

        Args:
            expected_length: 부르는 쪽이 읽은 이력 길이입니다. 그사이 다른 cycle이 덧붙였으면
                쓰지 않습니다.

        Raises:
            RelationLedgerConflictError: 저장된 이력 길이가 `expected_length`와 다를 때입니다.
        """


class RelationArrivals(ABC):
    """관계 판정을 받은 명제입니다. 관계 없음으로 끝난 명제도 들어 있어 다시 묻지 않습니다.

    관계 이력에는 간선이 생긴 명제만 남으므로 따로 둡니다.
    """

    @abstractmethod
    async def load_judged_propositions(self, note_id: Tsid) -> frozenset[str]: ...

    @abstractmethod
    async def record_judged_propositions(self, note_id: Tsid, propositions: Sequence[str]) -> None:
        """덧붙이기만 합니다. 이미 기록된 명제를 다시 넣어도 됩니다."""


class RelationLedgerError(Exception):
    """이력을 읽거나 쓰지 못했습니다. 이 cycle의 관계만 실패하고 lane은 계속 돕니다."""


class RelationLedgerConflictError(RelationLedgerError):
    """읽은 뒤 다른 쪽이 이력을 덧붙였습니다. 이력을 다시 읽고 cycle을 다시 돌립니다."""


class RelationJudgeError(Exception):
    """판정 응답을 관계 답으로 읽지 못했습니다."""


class RelationJudge(ABC):
    @abstractmethod
    async def judge_relations(self, query: RelationQuery) -> Mapping[str, Sequence[int]]:
        """관계 종류 → 그 질문 안에서 1부터 매긴 후보 번호입니다.

        번호가 후보 범위 안인지는 보장하지 않습니다. 걸러내는 것은 부르는 쪽입니다.

        Raises:
            RelationJudgeError: 응답이 질문 모양이 아닐 때입니다.
        """
