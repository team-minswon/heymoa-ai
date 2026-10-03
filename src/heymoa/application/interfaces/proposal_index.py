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
    """아직 임베딩이 없는 행이 남았나입니다.

    **채운 개수로 대신할 수 없습니다.** provider 가 빈 응답을 정상으로 돌려주면 0 을
    채우고도 NULL 행이 남습니다. 그것을 "채울 것 없음" 으로 읽으면 그 회의의 벡터 축이
    영영 안 채워집니다.
    """
    abandoned: int = 0
    """provider 가 결정적으로 거절해 포기한 행 수입니다.

    **재시도 대상에서 뺍니다.** 안 빼면 그 행 하나가 회의를 영원히 동결 못 하게 하고
    매 주기 유료 호출을 냅니다. 커버리지에서는 여전히 미완이라 커터가 전량을 자릅니다.
    """


class ProposalIndexWriter(ABC):
    """실시간 선별이 읽는 색인의 쓰는 쪽입니다.

    저장 실패는 `StorageError`(`application/interfaces/storage.py`)로 올립니다.
    """

    @abstractmethod
    async def upsert_all(self, note_id: Tsid, proposals: Sequence[ProposalDto]) -> None:
        """서버 스냅숏의 명제를 색인하고, 그 명제를 낳은 배치 행에 잇습니다.

        **같은 것을 두 번 받아도 결과가 같습니다.** cycle 머리와 색인 작업이 스냅숏 전체를
        넣습니다 — content 가 그대로면 이미 산 임베딩도 그대로 둡니다.
        """

    @abstractmethod
    async def update_embeddings(self, note_id: Tsid, limit: int) -> EmbeddingFillDto:
        """임베딩이 아직 없는 명제와 배치를 채웁니다. 채운 수와 **남은 것이 있는지**를 냅니다.

        색인 작업이 cycle 밖에서 부르고 상한이 있습니다. 못 채운 것은 다음 주기가 채우고,
        그동안 나머지 두 축이 그 행을 씁니다.
        """

    @abstractmethod
    async def find_unembedded_notes(self, limit: int) -> tuple[Tsid, ...]:
        """임베딩을 아직 안 산 명제나 배치가 있는 회의입니다."""


@dataclass(frozen=True, slots=True)
class ShortlistQueryDto:
    note_id: Tsid
    text: str
    """표면형 축의 질의입니다. 지금 배치(또는 창까지)의 전사 원문입니다."""
    embedding: tuple[float, ...] | None
    """질의 임베딩입니다. 없으면 의미 축 없이 두 축으로 섭니다."""


@dataclass(frozen=True, slots=True)
class RelatedQueryDto:
    """관계를 물을 명제 하나의 질의입니다."""

    proposal_id: Tsid
    text: str
    """표면형 축의 질의입니다. 명제 본문과 그 근거 발화입니다."""


@dataclass(frozen=True, slots=True)
class ProposalScoreDto:
    """색인이 이 명제에 대해 잰 값입니다. 순위와 RRF 는 부르는 쪽이 냅니다."""

    proposal_id: Tsid
    surface: float
    semantic: float | None
    revival_place: int | None = None
    """이 명제를 낳은 배치가 지금 발화와 몇 번째로 닮았나입니다. 낮을수록 가깝습니다.

    **본문이 달라진 명제를 되살리는 경로입니다.** AMEND 로 content 가 바뀌면 표면형 축에
    안 걸리고 명제 임베딩도 새로 사야 하는데, 그 명제를 낳은 순간의 전사는 지금 발화와
    닮아 있습니다. 어느 배치에도 안 걸리면 `None` 이고 이 축에 안 섭니다.
    """


class ProposalIndexReader(ABC):
    """저장 실패는 `StorageError`(`application/interfaces/storage.py`)로 올립니다."""

    @abstractmethod
    async def find_scores(self, probe: ShortlistQueryDto) -> tuple[ProposalScoreDto, ...]:
        """이 회의 명제의 검색 축을 재서 돌려줍니다. **질의 하나입니다.**

        cycle 안에서 도는 자리라 회의 수에 상관없이 왕복이 하나여야 합니다.

        색인이 모르는 명제는 안 실립니다. 그 명제는 검색 축 없이 순위에 섭니다.
        """

    @abstractmethod
    async def find_related_scores(
        self, note_id: Tsid, probes: Sequence[RelatedQueryDto]
    ) -> tuple[tuple[ProposalScoreDto, ...], ...]:
        """명제마다 이 회의 명제의 검색 축을 잽니다. **질의 수와 관계없이 질의 하나입니다.**

        결과는 `probes` 순서입니다. 의미 축은 그 명제가 색인에 가진 임베딩으로 재므로 임베딩을
        새로 사지 않고, 아직 없으면 의미 축 없이 섭니다. 되살리기 축은 재지 않습니다.
        """
