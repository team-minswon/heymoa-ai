from dataclasses import dataclass

from heymoa.application.policies.callback import CallbackTarget
from heymoa.domain.entities.transcript import Transcript

__all__ = ["AnalysisJob"]


@dataclass(frozen=True, slots=True)
class AnalysisJob:
    analysis_id: str
    note_id: str
    """다시 분석해도 그대로입니다. `analysis_id`와 달라서 색인의 열쇠가 됩니다."""

    transcript: Transcript
    callback: CallbackTarget

    def __post_init__(self) -> None:
        if not self.analysis_id:
            raise ValueError("analysis_id가 비었습니다")
        if not self.note_id:
            raise ValueError("note_id가 비었습니다")
