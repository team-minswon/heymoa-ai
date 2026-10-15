from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from heymoa.application.dto.live.change import ChangeDto
from heymoa.application.dto.live.snapshot import LiveSnapshotDto
from heymoa.application.dto.relations import (
    RelateAnswerDto,
    RelateRequestDto,
    RelationCountsDto,
    RelationHistoryDto,
    RelationQueryDto,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.relation_lifecycle import (
    EndpointChange,
    RelationEdgeVo,
    RelationEventVo,
    RelationStateVo,
    fold_relation_events,
    split_foldable_events,
)

__all__ = [
    "RelationQueueRepository",
    "RelationFlow",
    "RelationJudge",
    "RelationJudgeError",
    "RelationEventRepository",
    "RelationLedgerAuthError",
    "RelationLedgerError",
    "RelationLedgerRejectedError",
    "RelationLinker",
    "RelationProgress",
    "RelationClaimRepository",
    "UnjudgedNoteDto",
]


class RelationLinker(Protocol):
    async def link_relations(
        self, request: RelateRequestDto, run_key: str
    ) -> RelateAnswerDto | None:
        """새 명제마다 「결정의 이유」 후보 하나와 그 쪽을 고릅니다. 못 읽은 답이 정해진 횟수만큼
        이어지면 None 입니다. 일시 장애도 같은 횟수 안에서 다시 부르고, 마지막까지 장애면 올립니다."""
        ...


class RelationProgress(ABC):
    """회의 중 관계 thread 가 어디까지 봤나입니다. 저장 실패는 `StorageError` 로 올립니다."""

    @abstractmethod
    async def find_linked_proposals(self, note_id: Tsid) -> frozenset[str]:
        """관계를 이미 본 명제입니다. 그 밖의 열린 명제가 다음 구간의 새 명제입니다."""

    @abstractmethod
    async def mark_linked_proposals(self, note_id: Tsid, proposal_ids: Sequence[str]) -> None: ...

    @abstractmethod
    async def save_endpoint_changes(
        self, note_id: Tsid, changes: Sequence[tuple[str, EndpointChange]]
    ) -> None:
        """추출이 적용한 끝점 변화를 쌓습니다. 관계 thread 가 다음 구간에 반응합니다."""

    @abstractmethod
    async def find_endpoint_changes(self, note_id: Tsid) -> tuple[tuple[str, EndpointChange], ...]:
        """쌓인 순서대로입니다."""

    @abstractmethod
    async def drop_endpoint_changes(self, note_id: Tsid, count: int) -> None:
        """앞에서부터 `count` 개를 지웁니다. 그사이 새로 쌓인 것은 남습니다."""


class RelationEventRepository(ABC):
    """한 회의의 관계 이력입니다.

    이력은 추가만 합니다. 부르는 쪽은 읽은 이력을 접어 현재 상태를 계산합니다. 한 회의를 쓰는
    쪽은 회의 담당(`RelationClaimRepository`)이 하나로 막습니다.
    """

    @abstractmethod
    async def find_all_by_note_id(self, note_id: Tsid) -> tuple[RelationEventVo, ...]:
        """회의의 이력 전체를 순서대로 냅니다.

        Raises:
            RelationLedgerError: 이력을 읽지 못했을 때입니다. 부르는 쪽은 읽지 못한 채로 쓰지 않습니다.
        """

    async def find_history_by_note_id(self, note_id: Tsid) -> RelationHistoryDto:
        """이력과, 우리 사건으로 읽지 못해 뺀 사건 수입니다. 관계 흐름이 읽는 자리입니다.

        Raises:
            RelationLedgerError: 이력을 읽지 못했을 때입니다.
        """
        return RelationHistoryDto(await self.find_all_by_note_id(note_id))

    @abstractmethod
    async def save_all(
        self, note_id: Tsid, cycle_key: Tsid, events: Sequence[RelationEventVo]
    ) -> tuple[str | None, ...]:
        """판정 바퀴 하나의 사건 묶음을 덧붙입니다. 원장은 사건마다 받거나 거절합니다.

        거절된 사건은 다시 보내지 않습니다. 실패한 묶음도 그대로 다시 보내지 않고, 다음 바퀴가 이력을
        다시 읽어 새로 만듭니다.

        Args:
            cycle_key: 판정 바퀴의 식별자입니다. 같은 값으로 다시 보내면 첫 결과를 그대로 받습니다.

        Returns:
            보낸 사건과 같은 순서로 거절 사유입니다. 받은 사건은 `None` 입니다.
        """

    async def find_states_by_note_id(self, note_id: Tsid) -> dict[RelationEdgeVo, RelationStateVo]:
        """회의의 관계마다 이력을 접은 현재 상태입니다. 회의 뒤 분석이 읽는 자리입니다.

        Raises:
            RelationHistoryError: 이력이 관계 생애주기 규칙을 어길 때입니다.
        """
        kept, _ = split_foldable_events(await self.find_all_by_note_id(note_id))
        return fold_relation_events(kept)


@dataclass(frozen=True, slots=True)
class UnjudgedNoteDto:
    """색인에 열린 명제가 있는데 관계 판정을 아직 안 받은 회의입니다."""

    note_id: Tsid
    watermark_sequence: int
    """마지막으로 적용한 전사입니다. 스냅숏을 이 자리로 읽습니다."""
    propositions: frozenset[str]
    """색인이 열렸다고 아는, 판정을 안 받은 명제입니다. 비면 다 판정한 회의라 표시만 지웁니다."""
    mark: int
    """읽은 때의 판정 대기 표시 번호입니다. 그사이 새로 표시됐으면 `mark_drained` 가 지우지 않습니다."""
    ended: bool = False


class RelationQueueRepository(ABC):
    """관계 판정을 받은 명제입니다. 관계 없음으로 끝난 명제도 들어 있어 다시 묻지 않습니다.

    관계 이력에는 간선이 생긴 명제만 남으므로 따로 둡니다.

    저장 실패는 `StorageError`(`application/interfaces/storage.py`)로 올립니다.
    """

    @abstractmethod
    async def find_unjudged_notes(self, limit: int) -> tuple[UnjudgedNoteDto, ...]:
        """판정 대기로 표시된 회의를 오래 기다린 것부터 냅니다. lane 이 서 있고 적용한 전사가 있어야 합니다.

        색인에 열린 명제가 들어오면 그 회의를 표시합니다. 신호를 놓친 회의를 폴링이 잇는 자리이고,
        끝난 회의의 남은 도착분도 여기서 끝까지 판정합니다. 멈춘 lane 은 스냅숏을 못 읽으므로 내지 않습니다.
        """

    @abstractmethod
    async def defer_mark(self, note_id: Tsid) -> None:
        """판정 대기 순서를 지금으로 미룹니다. 물러나는 회의가 폴링 몫의 앞자리를 차지하지 않게 합니다."""

    @abstractmethod
    async def mark_drained(self, note_id: Tsid, mark: int) -> None:
        """판정 안 받은 열린 명제가 없고 `mark` 뒤로 새 표시가 없으면 판정 대기 표시를 지웁니다."""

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


class RelationLedgerAuthError(RelationLedgerError):
    """원장이 우리 내부 토큰을 받지 않습니다. 설정을 고치면 같은 요청이 통과하므로 물러나며 다시 돕니다."""


class RelationLedgerRejectedError(RelationLedgerError):
    """원장이 요청 자체를 받지 않습니다. 같은 요청을 다시 해도 같으므로 다시 하지 않습니다."""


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
