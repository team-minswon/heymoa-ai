from typing import Protocol

from heymoa.application.dto.meeting_analysis.progress import AnalysisProgress
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["MeetingAnalysisProgress"]


class MeetingAnalysisProgress(Protocol):
    """회의 진행과 전체 시도 이력을 같은 읽기로 제공합니다. 조회 오류는 전파합니다."""

    async def load_progress(self, note_id: Tsid) -> AnalysisProgress:
        """terminal·실패 이력을 포함하며, 저장된 진행이 없는 경우와 조회 실패를 구분합니다."""
        ...
