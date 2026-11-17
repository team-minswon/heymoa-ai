from dataclasses import dataclass

from heymoa.application.dto.live.change import ChangeDto, DroppedDto
from heymoa.application.dto.live.model_input import ModelInputDto

__all__ = ["ClassificationResultDto"]


@dataclass(frozen=True, slots=True)
class ClassificationResultDto:
    """한 주기의 판정입니다. 모델이 본 것(`model_input`)과 거기서 나온 변경·탈락입니다."""

    model_input: ModelInputDto
    changes: tuple[ChangeDto, ...]
    drops: tuple[DroppedDto, ...]
    raw_delta_count: int
    """모델이 낸 항목 수입니다. 버린 항목도 셉니다."""
    semantic_unit_count: int
    raw_delta_saturated: bool
    semantic_unit_saturated: bool
    model_version: str
    prompt_version: str
    tokenizer_version: str
    shortlist_version: str
    analysis: str = ""
    """모델이 두 배열보다 먼저 채운 진단 칸입니다. 서버로 보내지 않습니다."""
    trimmed_references: int = 0
    """인용 합계 상한 때문에 잘라 낸 앞 맥락 참조 수입니다."""

    @property
    def partial_invalid(self) -> bool:
        return bool(self.drops)
