from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass

from heymoa.application.dto.candidate_feed import FeedEvidence, FeedRevision
from heymoa.application.identifiers.tsid import Tsid

__all__ = [
    "ContextIndex",
    "EvidenceAddition",
    "IndexedCandidate",
    "ShortlistIndex",
    "ShortlistProbe",
]


@dataclass(frozen=True, slots=True)
class EvidenceAddition:
    candidate_id: Tsid
    revision: int
    evidence: tuple[FeedEvidence, ...]


class ContextIndex(ABC):
    """실시간 선별이 읽는 색인의 쓰는 쪽입니다."""

    @abstractmethod
    async def upsert_candidates(self, note_id: Tsid, revisions: Sequence[FeedRevision]) -> None:
        """후보를 색인하고, 그 후보를 낳은 배치 행에 잇습니다.

        **같은 것을 두 번 받아도 결과가 같습니다.** 재기동 직후가 그 경로입니다 — 낮은
        revision 은 무시하고, content 가 그대로면 이미 산 임베딩도 그대로 둡니다.
        """

    @abstractmethod
    async def add_evidence(self, note_id: Tsid, additions: Sequence[EvidenceAddition]) -> None:
        """REAFFIRM 이 더한 근거를 해당 revision 에 붙입니다. 이미 있으면 아무것도 안 합니다."""

    @abstractmethod
    async def fill_embeddings(self, note_id: Tsid, limit: int) -> int:
        """임베딩이 아직 없는 후보와 배치를 채우고 채운 수를 돌려줍니다.

        **cycle 밖입니다.** 임베딩을 기다리는 것은 질의 하나뿐이고, 색인 쪽은 한 주기
        늦어도 나머지 두 축이 그동안 그 행을 씁니다.
        """


@dataclass(frozen=True, slots=True)
class ShortlistProbe:
    note_id: Tsid
    text: str
    """표면형 축의 질의입니다. 지금 배치(또는 창까지)의 전사 원문입니다."""
    embedding: tuple[float, ...] | None
    """질의 임베딩입니다. 없으면 의미 축 없이 두 축으로 섭니다."""


@dataclass(frozen=True, slots=True)
class IndexedCandidate:
    """색인이 이 후보에 대해 잰 값입니다. 순위와 RRF 는 부르는 쪽이 냅니다."""

    candidate_id: Tsid
    revision: int
    surface: float
    semantic: float | None
    last_evidence_sequence: int | None


class ShortlistIndex(ABC):
    @abstractmethod
    async def measure(self, probe: ShortlistProbe) -> tuple[IndexedCandidate, ...]:
        """열려 있는 후보의 세 축을 재서 돌려줍니다. **질의 하나입니다.**

        cycle 안에서 도는 자리라 회의 수에 상관없이 왕복이 하나여야 합니다.
        """
