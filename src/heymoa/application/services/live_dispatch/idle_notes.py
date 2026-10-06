"""할 일이 없다고 읽은 회의를 기억해, 목록이 그대로인 동안 진행 상태를 다시 읽지 않습니다.

인스턴스마다 메모리에만 둡니다. 프로세스가 다시 뜨면 비어서 처음부터 읽습니다.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from heymoa.application.dto.live.dispatch import LiveNoteStateDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.live_dispatch.discovery import DiscoveredNote
from heymoa.domain.value_objects.live_dispatch import LaneStatus

__all__ = ["IdleNotes"]


@dataclass(frozen=True, slots=True)
class _Idle:
    max_sequence: int
    ended: bool
    until: datetime | None
    """대기 칸이 다시 들 시각입니다. 그때부터는 다시 읽습니다."""


class IdleNotes:
    def __init__(self) -> None:
        self._notes: dict[Tsid, _Idle] = {}

    def is_idle(self, candidate: DiscoveredNote, now: datetime) -> bool:
        """할 일 없다고 읽은 뒤 목록의 전사 번호·종료 여부가 그대로이고 대기 칸이 들 때가 아닌가입니다."""
        idle, discovery = self._notes.get(candidate.note_id), candidate.discovery
        if idle is None or discovery is None:
            return False
        unchanged = (discovery.max_sequence, discovery.meeting_ended) == (
            idle.max_sequence,
            idle.ended,
        )
        return unchanged and (idle.until is None or now < idle.until)

    def remember(self, candidate: DiscoveredNote, state: LiveNoteStateDto) -> None:
        """할 일 없다고 거른 회의를 적습니다. 다른 까닭으로 쉬는 회의는 적지 않고 잊습니다.

        읽을 전사가 아예 없을 때만 적습니다. 꼬리가 게이트 시간을 기다려 쉬는 회의는 목록이 그대로여도
        시간이 되면 읽어야 합니다.
        """
        discovery, progress = candidate.discovery, state.progress
        if (
            discovery is None
            or progress is None
            or progress.lane_status is not LaneStatus.ACTIVE
            or state.attempt is not None
            or state.waiting_due
            or not (progress.is_complete() or discovery.max_sequence <= progress.watermark_sequence)
        ):
            self.forget(candidate.note_id)
            return
        self._notes[candidate.note_id] = _Idle(
            discovery.max_sequence, discovery.meeting_ended, state.next_waiting_at
        )

    def forget(self, note_id: Tsid) -> None:
        self._notes.pop(note_id, None)

    def retain(self, listed: Iterable[Tsid]) -> None:
        """이번 목록에 없는 회의는 잊습니다."""
        kept = set(listed)
        self._notes = {note_id: idle for note_id, idle in self._notes.items() if note_id in kept}
