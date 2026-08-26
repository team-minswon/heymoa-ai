from dataclasses import dataclass
from enum import StrEnum

__all__ = ["RetrievalChannel", "RetrievalPolicy"]


class RetrievalChannel(StrEnum):
    VECTOR = "VECTOR"
    TRIGRAM = "TRIGRAM"


@dataclass(frozen=True, slots=True)
class RetrievalPolicy:
    """기본이 `TRIGRAM` 하나인 것은 하이브리드가 아직 판정되지 않아서입니다."""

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
