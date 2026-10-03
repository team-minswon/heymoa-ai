from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from heymoa.application.dto.live.change import ChangeDto
from heymoa.application.dto.live.snapshot import LiveSnapshotDto
from heymoa.application.dto.relations import RelationCountsDto, RelationQueryDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.relation_lifecycle import (
    RelationEdgeVo,
    RelationEventVo,
    RelationStateVo,
    fold_relation_events,
)

__all__ = [
    "RelationQueueRepository",
    "RelationFlow",
    "RelationJudge",
    "RelationJudgeError",
    "RelationEventRepository",
    "RelationLedgerConflictError",
    "RelationLedgerError",
    "RelationClaimRepository",
    "UnjudgedNoteDto",
]


class RelationEventRepository(ABC):
    """한 회의의 관계 이력입니다. 실시간 흐름의 작업 원장이고, 최종 관계는 회의 뒤 분석의
    RELATIONS 본문으로 server 에 갑니다(`docs/decisions/2026-10-01-relation-ledger-in-ai-db.md`).

    이력은 추가만 합니다. 부르는 쪽은 읽은 이력을 접어 현재 상태를 계산합니다.
    """

    @abstractmethod
    async def find_all_by_note_id(self, note_id: Tsid) -> tuple[RelationEventVo, ...]: ...

    @abstractmethod
    async def save_all(
        self, note_id: Tsid, expected_length: int, events: Sequence[RelationEventVo]
    ) -> None:
        """사건 묶음을 전부 덧붙이거나 하나도 덧붙이지 않습니다.

        Args:
            expected_length: 부르는 쪽이 읽은 이력 길이입니다. 그사이 다른 cycle이 덧붙였으면
                쓰지 않습니다.

        Raises:
            RelationLedgerConflictError: 저장된 이력 길이가 `expected_length`와 다를 때입니다.
        """

    async def find_states_by_note_id(self, note_id: Tsid) -> dict[RelationEdgeVo, RelationStateVo]:
        """회의의 관계마다 이력을 접은 현재 상태입니다. 회의 뒤 분석이 읽는 자리입니다.

        Raises:
            RelationHistoryError: 이력이 관계 생애주기 규칙을 어길 때입니다.
        """
        return fold_relation_events(await self.find_all_by_note_id(note_id))


@dataclass(frozen=True, slots=True)
class UnjudgedNoteDto:
    """색인에 열린 명제가 있는데 관계 판정을 아직 안 받은 회의입니다."""

    note_id: Tsid
    watermark_sequence: int
    """마지막으로 적용한 전사입니다. 스냅숏을 이 자리로 읽습니다."""
    propositions: frozenset[str]
    """색인이 열렸다고 아는, 판정을 안 받은 명제입니다."""


class RelationQueueRepository(ABC):
    """관계 판정을 받은 명제입니다. 관계 없음으로 끝난 명제도 들어 있어 다시 묻지 않습니다.

    관계 이력에는 간선이 생긴 명제만 남으므로 따로 둡니다.

    저장 실패는 `StorageError`(`application/interfaces/storage.py`)로 올립니다.
    """

    @abstractmethod
    async def find_unjudged_notes(self, limit: int) -> tuple[UnjudgedNoteDto, ...]:
        """lane 이 서 있고 적용한 전사가 있는 **진행 중** 회의만 냅니다. 신호를 놓친 회의를 폴링이 잇는 자리입니다.

        분류 lane 이 종료 경계를 적은 회의는 끝난 것이라 내지 않습니다. 그 관계는 회의 뒤 분석이 맡습니다.
        """

    @abstractmethod
    async def find_judged_by_note_id(self, note_id: Tsid) -> frozenset[str]: ...

    @abstractmethod
    async def save_judged(self, note_id: Tsid, propositions: Sequence[str]) -> None:
        """덧붙이기만 합니다. 이미 기록된 명제를 다시 넣어도 됩니다."""


class RelationClaimRepository(ABC):
    """회의 하나의 관계 흐름을 태스크 하나만 돌리게 하는 담당입니다. 판정 동안 연결을 쥐지 않습니다.

    저장 실패는 `StorageError`(`application/interfaces/storage.py`)로 올립니다.
    """

    @abstractmethod
    async def claim(self, note_id: Tsid, owner: Tsid, seconds: float) -> bool:
        """담당이 비었거나 지났으면 `owner` 가 `seconds` 동안 잡고 참을 냅니다. 남이 쥐고 있으면 거짓입니다."""

    @abstractmethod
    async def unclaim(self, note_id: Tsid, owner: Tsid) -> None:
        """`owner` 가 쥔 담당만 놓습니다. 지나서 남이 넘겨받은 담당은 건드리지 않습니다."""


class RelationLedgerError(Exception):
    """이력을 읽거나 쓰지 못했습니다. 이 cycle의 관계만 실패하고 lane은 계속 돕니다."""


class RelationLedgerConflictError(RelationLedgerError):
    """읽은 뒤 다른 쪽이 이력을 덧붙였습니다. 이력을 다시 읽고 cycle을 다시 돌립니다."""


class RelationJudgeError(Exception):
    """판정 응답을 관계 답으로 읽지 못했습니다."""


class RelationJudge(ABC):
    @abstractmethod
    async def judge_relations(self, query: RelationQueryDto) -> Mapping[str, Sequence[int]]:
        """관계 종류 → 그 질문 안에서 1부터 매긴 후보 번호입니다.

        번호가 후보 범위 안인지는 보장하지 않습니다. 걸러내는 것은 부르는 쪽입니다.

        Raises:
            RelationJudgeError: 응답이 질문 모양이 아닐 때입니다.
        """


class RelationFlow(ABC):
    @abstractmethod
    async def run_relations(
        self, snapshot: LiveSnapshotDto, changes: Sequence[ChangeDto]
    ) -> RelationCountsDto | None:
        """스냅숏에서 판정 안 받은 명제의 관계를 묻고, `changes` 의 끝점 변화에 반응해 이력에 덧붙입니다.

        도착 하나의 판정 실패·시간 초과는 그 도착의 관계 없음입니다. 이력을 읽거나 쓰지 못하면
        올립니다 — 판정받은 것으로 안 적혀 다음 흐름이 다시 묻습니다.

        Returns:
            한 일의 수. 도착도 끝점 변화도 없어 부르지 않았으면 `None` 입니다.
        """
