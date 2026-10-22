from dataclasses import dataclass
from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

__all__ = ["InternalSearchPolicy", "RetrievalChannel", "TranscriptSearchPolicy"]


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


class InternalSearchPolicy(BaseModel):
    """server 가 부르는 대상별 검색 경로가 한 번에 돌려주는 결과 수입니다.

    외부 에이전트가 쓰는 양을 보고 배포마다 조정합니다. 상한을 넘는 요청은 줄이지 않고 거절합니다.
    """

    model_config = ConfigDict(frozen=True)

    default_limit: int = Field(gt=0)
    """요청이 `limit` 을 생략했을 때의 수입니다."""

    max_limit: int = Field(gt=0)

    @model_validator(mode="after")
    def _require_default_within_max(self) -> Self:
        if self.default_limit > self.max_limit:
            raise ValueError("기본 결과 수가 상한보다 큽니다")
        return self
