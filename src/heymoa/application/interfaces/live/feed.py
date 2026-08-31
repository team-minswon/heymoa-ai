from abc import ABC, abstractmethod
from dataclasses import dataclass

from heymoa.application.dto.candidate_feed import CandidateOperationPage
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["CandidateOperationFeed", "FeedPosition", "LiveFeedCursors"]


class CandidateOperationFeed(ABC):
    @abstractmethod
    async def operations(
        self, note_id: Tsid, *, since: str | None, limit: int
    ) -> CandidateOperationPage:
        """커서 이후의 operation 을 오래된 순으로 받습니다.

        `since` 가 `None` 이면 처음부터입니다 — 색인이 비어 있을 때의 백필 경로입니다.
        실패는 `LiveRetryableError` · `LiveAuthError` · `LiveContractError` 셋으로
        갈라서 올립니다. 사라진 note 는 `LiveSnapshotStoppedError` 입니다.
        """


@dataclass(frozen=True, slots=True)
class FeedPosition:
    note_id: Tsid
    cursor: str | None


class LiveFeedCursors(ABC):
    """피드를 어디까지 소비했나입니다. 커서는 ai 소유입니다 (PRO-33)."""

    @abstractmethod
    async def active(self) -> tuple[FeedPosition, ...]:
        """아직 소비자가 있는 회의만 돌려줍니다.

        **끝난 회의는 안 옵니다.** shortlist 가 없어지면 그 노트의 후보 색인은 동결되고,
        그러면 영구 원장 전체를 매 주기 훑지 않습니다.
        """

    @abstractmethod
    async def save(self, note_id: Tsid, cursor: str) -> None:
        """소비한 마지막 행의 커서를 남깁니다. 재기동은 여기서 이어 받습니다."""
