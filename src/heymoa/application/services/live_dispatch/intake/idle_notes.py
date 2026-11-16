"""할 일 없는 회의를 가립니다.

할 일 없다고 읽은 회의를 기억해 목록이 그대로인 동안 진행 상태를 다시 읽지 않고, 서버가 끝을 알리지 않은
채 전사가 오래 멈춘 회의를 멈춘 lane 으로 내릴지 판정합니다. 기억은 인스턴스마다 메모리에만 둡니다 —
프로세스가 다시 뜨면 비어서 처음부터 읽습니다. 멈춘 시간은 DB 의 진행 시각으로 재서 재기동에 흔들리지 않습니다.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from heymoa.application.dto.live.dispatch import LiveNoteStateDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.live_dispatch.intake.discovery import DiscoveredNote
from heymoa.domain.value_objects.live_dispatch import LaneStatus

__all__ = ["IdleNotes", "is_reawakened"]


@dataclass(frozen=True, slots=True)
class _Idle:
    max_sequence: int
    ended: bool
    until: datetime | None
    """멈춘 lane 으로 내릴 시각입니다. 그때부터는 다시 읽습니다."""


class IdleNotes:
    def __init__(self, stop_after: timedelta) -> None:
        """Args:
        stop_after: 전사가 이만큼 멈춘 회의를 멈춘 lane 으로 내립니다(`idle_lane_stop_seconds`).
        """
        self._notes: dict[Tsid, _Idle] = {}
        self._stop_after = stop_after

    def is_idle(self, candidate: DiscoveredNote, now: datetime) -> bool:
        """할 일 없다고 읽은 뒤 목록의 전사 번호·종료 여부가 그대로이고 다시 볼 시각 전인가입니다."""
        idle, discovery = self._notes.get(candidate.note_id), candidate.discovery
        if idle is None or discovery is None:
            return False
        unchanged = (discovery.max_sequence, discovery.meeting_ended) == (
            idle.max_sequence,
            idle.ended,
        )
        return unchanged and (idle.until is None or now < idle.until)

    def is_stalled(self, candidate: DiscoveredNote, state: LiveNoteStateDto, now: datetime) -> bool:
        """서버가 끝을 알리지 않은 채 전사가 `stop_after` 넘게 멈췄고 다시 들 구간도 없는가입니다."""
        stop_at = self._stop_at(candidate, state)
        return stop_at is not None and now >= stop_at

    def remember(self, candidate: DiscoveredNote, state: LiveNoteStateDto) -> None:
        """할 일 없다고 거른 회의를 적습니다. 다른 까닭으로 쉬는 회의는 적지 않고 잊습니다.

        읽을 전사가 아예 없을 때만 적습니다. 꼬리가 게이트 시간을 기다려 쉬는 회의는 목록이 그대로여도
        시간이 되면 읽어야 합니다. 대기 칸이 남은 회의도 적지 않습니다 — 다시 들 시각을 운영자 명령이 DB 에서
        당기면 이 기억은 그것을 모른 채 옛 시각까지 건너뜁니다.
        """
        discovery = candidate.discovery
        if (
            discovery is None
            or state.next_waiting_at is not None
            or not _has_nothing_to_do(candidate, state)
        ):
            self.forget(candidate.note_id)
            return
        self._notes[candidate.note_id] = _Idle(
            discovery.max_sequence, discovery.meeting_ended, self._stop_at(candidate, state)
        )

    def forget(self, note_id: Tsid) -> None:
        self._notes.pop(note_id, None)

    def retain(self, listed: Iterable[Tsid]) -> None:
        """이번 목록에 없는 회의는 잊습니다."""
        kept = set(listed)
        self._notes = {note_id: idle for note_id, idle in self._notes.items() if note_id in kept}

    def _stop_at(self, candidate: DiscoveredNote, state: LiveNoteStateDto) -> datetime | None:
        """멈춘 lane 으로 내릴 시각입니다. 끝난 회의·다시 들 구간이 있는 회의는 내리지 않아 없습니다."""
        discovery, progress = candidate.discovery, state.progress
        if (
            discovery is None
            or progress is None
            or progress.last_progress_at is None
            or discovery.meeting_ended
            or progress.boundary_sequence is not None
            or state.next_waiting_at is not None
            or not _has_nothing_to_do(candidate, state)
        ):
            return None
        return progress.last_progress_at + self._stop_after


def is_reawakened(candidate: DiscoveredNote, state: LiveNoteStateDto) -> bool:
    """멈춘 lane 의 회의를 목록이 새 전사나 끝과 함께 실었나입니다. 새 회의처럼 다시 이어 봅니다."""
    discovery, progress = candidate.discovery, state.progress
    return (
        discovery is not None
        and progress is not None
        and progress.lane_status is LaneStatus.STOPPED_IDLE
        and (discovery.meeting_ended or discovery.has_new_since(progress.watermark_sequence))
    )


def _has_nothing_to_do(candidate: DiscoveredNote, state: LiveNoteStateDto) -> bool:
    discovery, progress = candidate.discovery, state.progress
    return (
        discovery is not None
        and progress is not None
        and progress.lane_status is LaneStatus.ACTIVE
        and state.attempt is None
        and not state.waiting_due
        and (progress.is_complete() or not discovery.has_new_since(progress.watermark_sequence))
    )
