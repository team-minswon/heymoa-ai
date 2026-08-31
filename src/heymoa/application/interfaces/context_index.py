from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass

from heymoa.application.dto.candidate_feed import FeedEvidence, FeedRevision
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.live_context import CandidateStatus

__all__ = [
    "ContextIndex",
    "EmbeddingFill",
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


@dataclass(frozen=True, slots=True)
class EmbeddingFill:
    filled: int
    pending: bool
    abandoned: int = 0
    """provider 가 결정적으로 거절해 포기한 행 수입니다.

    **재시도 대상에서 뺍니다.** 안 빼면 그 행 하나가 회의를 영원히 동결 못 하게 하고
    매 주기 유료 호출을 냅니다. 커버리지에서는 여전히 미완이라 커터가 전량을 자릅니다.
    """
    """아직 임베딩이 없는 행이 남았나입니다.

    **채운 개수로 대신할 수 없습니다.** provider 가 빈 응답을 정상으로 돌려주면 0 을
    채우고도 NULL 행이 남습니다. 그것을 "채울 것 없음" 으로 읽으면 그 회의의 벡터 축이
    영영 안 채워집니다.
    """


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
    async def fill_embeddings(self, note_id: Tsid, limit: int) -> EmbeddingFill:
        """임베딩이 아직 없는 후보와 배치를 채웁니다. 채운 수와 **남은 것이 있는지**를 냅니다.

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
    status: CandidateStatus
    """**색인이 아는 status 입니다.** snapshot 이 아직 OPEN 으로 실어도 여기가 CLOSED 면
    server 는 이미 닫은 것입니다 — 색인이 밀린 것이 아니라 앞선 것입니다."""
    surface: float
    semantic: float | None
    last_evidence_sequence: int | None
    revival_place: int | None = None
    """이 후보를 낳은 배치가 지금 발화와 몇 번째로 닮았나입니다. 낮을수록 가깝습니다.

    **본문이 달라진 후보를 되살리는 경로입니다.** AMEND 로 content 가 바뀌면 표면형 축에
    안 걸리고 후보 임베딩도 새로 사야 하는데, 그 후보를 낳은 순간의 전사는 지금 발화와
    닮아 있습니다. 어느 배치에도 안 걸리면 `None` 이고 이 축에 안 섭니다.
    """


class ShortlistIndex(ABC):
    @abstractmethod
    async def measure(self, probe: ShortlistProbe) -> tuple[IndexedCandidate, ...]:
        """이 회의 후보의 세 축을 재서 돌려줍니다. **질의 하나입니다.**

        cycle 안에서 도는 자리라 회의 수에 상관없이 왕복이 하나여야 합니다.

        **닫힌 후보도 빼지 않고 냅니다.** 여기서 거르면 부르는 쪽이 "색인이 모른다" 와
        "색인이 닫힌 것으로 안다" 를 구분할 수 없고, 뒤엣것을 피드 지연으로 오진합니다.
        """
