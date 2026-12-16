from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass

from heymoa.application.dto.live.proposal import ProposalDto
from heymoa.application.identifiers.tsid import Tsid

__all__ = [
    "ProposalIndexWriter",
    "EmbeddingFillDto",
    "ProposalScoreDto",
    "RelatedQueryDto",
    "ProposalIndexReader",
    "ShortlistQueryDto",
]


@dataclass(frozen=True, slots=True)
class EmbeddingFillDto:
    filled: int
    pending: bool
    """임베딩이 아직 없는 행이 남았는지입니다. 채운 수가 0 이어도 남은 행이 있을 수 있습니다."""
    abandoned: int = 0
    """provider 가 결정적으로 거절해 포기한 행 수입니다. 이 행은 재시도하지 않습니다."""


class ProposalIndexWriter(ABC):
    """실시간 선별이 읽는 명제 색인에 씁니다.

    저장 실패는 `StorageError` 로 올립니다.
    """

    @abstractmethod
    async def upsert_all(self, note_id: Tsid, proposals: Sequence[ProposalDto]) -> None:
        """서버 스냅숏의 명제를 색인하고, 그 명제를 낳은 배치 행에 잇습니다.

        같은 것을 두 번 받아도 결과가 같습니다. content 가 그대로면 이미 받은 임베딩도 그대로 둡니다.
        """

    @abstractmethod
    async def update_embeddings(self, note_id: Tsid, limit: int) -> EmbeddingFillDto:
        """임베딩이 아직 없는 명제와 배치를 `limit` 만큼 채웁니다. 못 채운 것은 다음 주기가 채웁니다.

        Returns:
            채운 수와 남은 행이 있는지입니다.
        """

    @abstractmethod
    async def find_unembedded_notes(self, limit: int) -> tuple[Tsid, ...]:
        """임베딩이 아직 없는 명제나 배치가 있는 회의를 돌려줍니다."""


@dataclass(frozen=True, slots=True)
class ShortlistQueryDto:
    note_id: Tsid
    text: str
    """표면형 축의 질의입니다. 지금 배치(또는 창까지)의 전사 원문입니다."""
    embedding: tuple[float, ...] | None
    """질의 임베딩입니다. 없으면 의미 축 없이 나머지 두 축으로 잽니다."""


@dataclass(frozen=True, slots=True)
class RelatedQueryDto:
    """관계를 물을 명제 하나의 질의입니다."""

    proposal_id: Tsid
    text: str
    """표면형 축의 질의입니다. 명제 본문과 그 근거 발화입니다."""


@dataclass(frozen=True, slots=True)
class ProposalScoreDto:
    """색인이 명제 하나를 잰 값입니다. 순위와 RRF 는 부르는 쪽이 냅니다."""

    proposal_id: Tsid
    surface: float
    semantic: float | None
    revival_place: int | None = None
    """이 명제를 낳은 배치가 지금 발화와 닮은 순위입니다. 낮을수록 가깝고, 어느 배치에도 걸리지 않으면 None 입니다."""


class ProposalIndexReader(ABC):
    """실시간 선별을 위해 명제 색인을 잽니다. 저장 실패는 `StorageError` 로 올립니다."""

    @abstractmethod
    async def find_scores(self, probe: ShortlistQueryDto) -> tuple[ProposalScoreDto, ...]:
        """이 회의 명제의 검색 축을 질의 한 번으로 잽니다. 색인이 모르는 명제는 결과에 없습니다."""

    @abstractmethod
    async def find_related_scores(
        self, note_id: Tsid, probes: Sequence[RelatedQueryDto]
    ) -> tuple[tuple[ProposalScoreDto, ...], ...]:
        """명제마다 이 회의 명제의 검색 축을 잽니다. 질의 수와 관계없이 질의 한 번입니다.

        결과는 `probes` 순서입니다. 의미 축은 그 명제가 색인에 가진 임베딩으로 재고, 아직 없으면 의미 축
        없이 잽니다. 되살리기 축은 재지 않습니다.
        """
