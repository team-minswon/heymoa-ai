from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from typing import Protocol

from heymoa.application.dto.relations import (
    EndpointChangeDto,
    RelateAnswerDto,
    RelateRequestDto,
    RelationHistoryDto,
    RelationQueryDto,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.language import Language
from heymoa.domain.value_objects.relation_lifecycle import (
    RelationEdgeVo,
    RelationEventVo,
    RelationStateVo,
    fold_relation_events,
    split_foldable_events,
)

__all__ = [
    "RelationJudge",
    "RelationJudgeError",
    "RelationEventRepository",
    "RelationLedgerAuthError",
    "RelationLedgerError",
    "RelationLedgerRejectedError",
    "RelationLinker",
    "RelationProgress",
]


class RelationLinker(Protocol):
    async def link_relations(
        self, request: RelateRequestDto, run_key: str
    ) -> RelateAnswerDto | None:
        """후보별 관계 종류와 방향을 판정합니다. 미판정 새 명제도 함께 돌려줍니다.

        읽지 못한 답은 제한 횟수만큼 재시도한 뒤 None, 계속된 일시 장애는 예외입니다.
        """
        ...


class RelationProgress(ABC):
    """회의 중 관계 thread 가 어디까지 봤나입니다. 저장 실패는 `StorageError` 로 올립니다."""

    @abstractmethod
    async def find_linked_proposals(self, note_id: Tsid) -> frozenset[str]:
        """관계를 이미 본 명제입니다. 그 밖의 열린 명제가 다음 구간의 새 명제입니다."""

    @abstractmethod
    async def find_ready_proposals(self, note_id: Tsid) -> frozenset[str]:
        """색인에 들어 있고 임베딩을 마쳤거나 포기한 명제입니다. 그 밖의 새 명제는 의미 축이 없어 다음 구간으로 미룹니다."""

    @abstractmethod
    async def save_endpoint_changes(
        self, note_id: Tsid, changes: Sequence[EndpointChangeDto]
    ) -> None:
        """추출이 적용한 끝점 변화를 쌓습니다. 관계 thread 가 다음 구간에 반응합니다."""

    @abstractmethod
    async def find_endpoint_changes(self, note_id: Tsid) -> tuple[EndpointChangeDto, ...]:
        """쌓인 순서대로입니다."""

    @abstractmethod
    async def record_relation_advance(
        self,
        note_id: Tsid,
        advance_key: Tsid,
        batches: int,
        proposal_ids: Sequence[str],
        change_count: int,
    ) -> None:
        """관계 커서를 `batches` 까지 옮기고(뒤로는 안 감), 본 새 명제를 더하고, 반응한 끝점 변화를 앞에서
        `change_count` 개 지웁니다. 한 트랜잭션이고, `advance_key` 가 마지막으로 반영한 키와 같으면 같은 전진의
        재실행이라 아무것도 바꾸지 않습니다."""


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
        self,
        note_id: Tsid,
        cycle_key: Tsid,
        events: Sequence[RelationEventVo],
        language: Language,
    ) -> tuple[str | None, ...]:
        """판정 바퀴 하나의 사건 묶음을 덧붙입니다. 원장은 사건마다 받거나 거절합니다.

        거절된 사건은 다시 보내지 않습니다. 실패한 묶음도 그대로 다시 보내지 않고, 다음 바퀴가 이력을
        다시 읽어 새로 만듭니다.

        Args:
            cycle_key: 판정 바퀴의 식별자입니다. 같은 값으로 다시 보내면 첫 결과를 그대로 받습니다.
            language: 회의 언어입니다. 사건에 싣는 관계 라벨을 이 언어로 고릅니다.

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
