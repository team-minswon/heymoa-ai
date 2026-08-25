from dataclasses import dataclass
from enum import StrEnum

__all__ = ["RetrievalChannel", "RetrievalPolicy"]


class RetrievalChannel(StrEnum):
    """전사를 무엇으로 찾았는지입니다."""

    VECTOR = "VECTOR"
    TRIGRAM = "TRIGRAM"


@dataclass(frozen=True, slots=True)
class RetrievalPolicy:
    """레인 구성과 융합 상수입니다.

    `lanes`가 하나면 융합 없이 그 레인만 돕니다. 둘 이상이면 RRF로 합칩니다.
    기본이 `TRIGRAM` 하나인 것은 실험이 아직 하이브리드를 판정하지 않았기 때문입니다 —
    `pg_trgm`은 손으로 짠 2-gram을 이겼고 환언이 낮은 질의에서 벡터도 이겼지만,
    둘을 합친 쪽은 사전등록만 있고 결과가 없습니다.
    """

    lanes: tuple[RetrievalChannel, ...] = (RetrievalChannel.TRIGRAM,)
    rrf_k: int = 60
    trigram_threshold: float = 0.03

    def __post_init__(self) -> None:
        if not self.lanes:
            raise ValueError("레인이 하나도 없습니다")
        if len(set(self.lanes)) != len(self.lanes):
            raise ValueError("같은 레인을 두 번 넣었습니다")
        if self.rrf_k <= 0:
            raise ValueError("rrf_k는 양수여야 합니다")
        if not 0.0 < self.trigram_threshold <= 1.0:
            raise ValueError("trigram 문턱은 0과 1 사이여야 합니다")
