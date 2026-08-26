from dataclasses import dataclass
from enum import StrEnum

__all__ = ["RetrievalChannel", "TranscriptSearchPolicy"]


class RetrievalChannel(StrEnum):
    VECTOR = "VECTOR"
    TRIGRAM = "TRIGRAM"


@dataclass(frozen=True, slots=True)
class TranscriptSearchPolicy:
    """회의 **간** 전사 검색을 어느 축으로 하는가입니다.

    회의 **안** shortlist는 이것을 안 씁니다. 두 과제는 질의도 후보 수도 달라서 한쪽에서
    잰 값을 다른 쪽 기본값으로 쓰면 근거 없이 축이 바뀝니다. 실제로 그렇게 바꿨다가
    chat이 의미 축을 잃었습니다.
    """

    lanes: tuple[RetrievalChannel, ...]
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
