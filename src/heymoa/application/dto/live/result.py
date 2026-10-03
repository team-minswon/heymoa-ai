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
    """모델이 낸 항목 수입니다. 버린 것도 셉니다."""
    semantic_unit_count: int
    raw_delta_saturated: bool
    semantic_unit_saturated: bool
    model_version: str
    prompt_version: str
    tokenizer_version: str
    shortlist_version: str
    analysis: str = ""
    """모델이 두 배열보다 먼저 채운 칸입니다. **진단용이고 wire payload 에 안 실립니다.**

    이것이 없으면 아무것도 안 낸 cycle 을 개수로만 셀 수 있습니다 — 우리 회의 표본에서
    628 중 263 (41.9%) 이 그랬고, AI Hub 대조군에서는 547 중 43 (7.9%) 이었습니다.
    5 배 차이의 이유를 「내용이 없었다 / 전사를 못 읽었다 / 프롬프트가 보수적이다」로
    가르려면 그 cycle 이 무엇을 보고 무슨 생각을 했는지가 있어야 합니다.
    """
    trimmed_references: int = 0
    """인용 합계 상한 때문에 파생이 잘라 낸 앞 맥락 참조의 수입니다. 관측이 셉니다."""

    @property
    def partial_invalid(self) -> bool:
        return bool(self.drops)
