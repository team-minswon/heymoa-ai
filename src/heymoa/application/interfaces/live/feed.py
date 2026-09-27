from abc import ABC, abstractmethod
from dataclasses import dataclass

from heymoa.application.dto.proposal_changes import ProposalChangePage
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.live_dispatch import LaneStatus

__all__ = ["ProposalChangeFeed", "FeedPosition", "LiveFeedProgress"]


class ProposalChangeFeed(ABC):
    @abstractmethod
    async def changes(self, note_id: Tsid, *, since: str | None, limit: int) -> ProposalChangePage:
        """커서 이후의 변경을 오래된 순으로 받습니다.

        `since` 가 `None` 이면 처음부터입니다 — 색인이 비어 있을 때의 백필 경로입니다.
        실패는 `LiveRetryableError` · `LiveAuthError` · `LiveContractError` 셋으로
        갈라서 올립니다. 사라진 note 는 `LiveSnapshotStoppedError` 입니다.
        """


@dataclass(frozen=True, slots=True)
class FeedPosition:
    note_id: Tsid
    cursor: str | None
    processed_to_end: bool = False
    """dispatch 가 이 회의의 전사를 끝까지 처리했나입니다.

    **참이어도 곧바로 동결하지 않습니다.** 마지막 apply 가 만든 변경이 아직 피드에
    남아 있을 수 있어서, 그것까지 받아낸 뒤에야 `stop` 합니다.
    """
    watermark: int = 0
    """dispatch 가 처리한 마지막 전사 좌표입니다.

    피드 행은 apply 만 만들고 apply 뒤에 이 값이 오르므로, 오른 것이 곧 새 행의 신호입니다.
    """


class LiveFeedProgress(ABC):
    """피드를 어디까지 소비했나입니다. 커서는 ai 소유입니다 (PRO-33)."""

    @abstractmethod
    async def load_active_positions(self) -> tuple[FeedPosition, ...]:
        """아직 피드를 받아야 하는 회의를 돌려줍니다.

        **dispatch 의 진행 조건을 쓰지 않습니다.** 마지막 apply 로 처리가 끝나는 순간
        회의가 목록에서 빠지면 그 apply 가 만든 변경을 영영 못 받습니다. 여기서
        빠지는 것은 lane 이 멈췄거나 `stop` 으로 동결한 회의뿐입니다.
        """

    @abstractmethod
    async def save_cursor(self, note_id: Tsid, cursor: str, *, previous: str | None) -> bool:
        """소비한 마지막 행의 커서를 남깁니다. 재기동은 여기서 이어 받습니다.

        원장의 커서가 `previous` 일 때만 옮기고, 아니면 안 쓰고 `False` 입니다. 그 사이
        다른 소비자가 옮긴 것이라 덮으면 커서가 뒤로 갑니다. 커서는 불투명 문자열이라
        크기를 비교하지 않습니다.
        """

    @abstractmethod
    async def stop_feed(self, note_id: Tsid) -> None:
        """이 회의의 피드를 더 안 받습니다.

        끝까지 받아냈거나(소비자가 없어졌습니다) 계약 위반으로 그만둔 자리입니다.
        멈춘 것이 상태로 남아야 영구 원장을 매 주기 훑지 않습니다.
        """

    @abstractmethod
    async def block_lane(self, note_id: Tsid, status: LaneStatus, failure: str) -> None:
        """lane 을 멈춥니다. dispatch 와 같은 전이를 씁니다 — 원장이 하나입니다."""
