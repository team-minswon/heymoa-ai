"""이번 tick 이 한 노트에서 무엇을 들 것인가입니다. 워터마크 다음부터 REST 로 읽은 페이지입니다."""

from dataclasses import dataclass

from heymoa.application.dto.live.dispatch import LiveProgress
from heymoa.application.dto.live.segments import SegmentPage
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.source import LiveSource

__all__ = ["Intake", "NoteIntake"]


@dataclass(frozen=True, slots=True)
class Intake:
    """이번 tick 에 들 전사입니다."""

    page: SegmentPage
    reprocess: bool = False
    """대기 칸에서 다시 든 구간입니다. 워터마크 규칙을 안 받습니다."""


class NoteIntake:
    def __init__(self, source: LiveSource) -> None:
        self._source = source

    async def take(self, note_id: Tsid, progress: LiveProgress, *, read_new: bool) -> Intake | None:
        """Args:
            read_new: 새 전사를 읽을 때인가입니다. 끝난 회의나 새 것이 없는 회의면 거짓입니다.

        Returns:
            들 것. 들 것이 없으면 `None` 입니다.
        """
        if not read_new:
            return None
        page = await self._source.load_segments(note_id, after_sequence=progress.watermark_sequence)
        return Intake(page)
