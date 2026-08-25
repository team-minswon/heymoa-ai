from dataclasses import dataclass

from heymoa.application.policies.callback import CallbackTarget
from heymoa.domain.entities.ledger import CandidateLedger
from heymoa.domain.entities.transcript import Transcript

__all__ = ["AnalysisJob"]


@dataclass(frozen=True, slots=True)
class AnalysisJob:
    analysis_id: str
    note_id: str
    """다시 분석해도 그대로입니다. `analysis_id`와 달라서 색인의 열쇠가 됩니다."""

    transcript: Transcript
    callback: CallbackTarget

    ledger: CandidateLedger | None = None
    """회의 중에 쌓인 후보 원장입니다. **없을 수 있고, 없어도 분석은 그대로 됩니다.**

    실시간 lane이 아직 안 켜졌거나 멈춘 회의, 그리고 원장이 이 전사와 안 맞는 회의가
    여기 `None`으로 옵니다.
    """

    def __post_init__(self) -> None:
        if not self.analysis_id:
            raise ValueError("analysis_id가 비었습니다")
        if not self.note_id:
            raise ValueError("note_id가 비었습니다")
