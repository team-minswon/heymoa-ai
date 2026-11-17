"""잠그기 전에 이번 tick 에 볼 일이 있는 회의를 가립니다."""

from collections.abc import Callable
from datetime import datetime

from heymoa.application.dto.live.dispatch import LiveNoteStateDto, LiveProgressDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.errors import LiveContractError
from heymoa.application.policies.live_batching import WaitingTail
from heymoa.application.services.live_dispatch.intake.discovery import DiscoveredNote
from heymoa.application.services.live_dispatch.intake.idle_notes import is_reawakened
from heymoa.application.services.live_dispatch.reports import DispatchNoteReport
from heymoa.application.services.live_dispatch.validation import validate_stored_boundary
from heymoa.domain.value_objects.live_dispatch import LaneStatus

__all__ = ["NoteScreen", "discovery_error"]


class NoteScreen:
    """할 일 없는 회의를 거르고, 배치가 서기를 기다리는 꼬리를 기억합니다."""

    def __init__(self, clock: Callable[[], datetime]) -> None:
        self._clock = clock
        self._waiting: dict[Tsid, WaitingTail] = {}

    def retain(self, listed: set[Tsid]) -> None:
        """목록에서 빠진 회의의 꼬리를 버립니다."""
        self._waiting = {
            note_id: tail for note_id, tail in self._waiting.items() if note_id in listed
        }

    def record_waiting(self, note_id: Tsid, tail: WaitingTail) -> None:
        """배치가 서기를 기다리는 꼬리를 적습니다."""
        self._waiting[note_id] = tail

    def forget_waiting(self, note_id: Tsid) -> None:
        """회의의 꼬리를 버립니다."""
        self._waiting.pop(note_id, None)

    def idle_report(
        self, candidate: DiscoveredNote, state: LiveNoteStateDto
    ) -> DispatchNoteReport | None:
        """할 일이 없는 회의면 그 보고를, 잠그고 볼 일이 있으면 `None` 을 돌려줍니다.

        열린 시도나 다시 들 때가 된 대기 칸이 있는 회의는 거르지 않고 잠급니다.
        """
        progress = state.progress
        if is_reawakened(candidate, state):
            return None
        if progress is not None and progress.lane_status is not LaneStatus.ACTIVE:
            return DispatchNoteReport(candidate.note_id, lane_status=progress.lane_status)
        if (
            state.attempt is not None
            or state.waiting_due
            or discovery_error(candidate, progress) is not None
            or candidate.is_open_after_boundary(progress)
            or self.reads_new(candidate, progress)
        ):
            return None
        return DispatchNoteReport(candidate.note_id)

    def reads_new(self, candidate: DiscoveredNote, progress: LiveProgressDto | None) -> bool:
        """이번 tick 에 새 전사를 읽을 까닭이 있는지 봅니다."""
        complete = progress is not None and progress.is_complete()
        return not (complete or self._nothing_new(candidate, progress))

    def _nothing_new(self, candidate: DiscoveredNote, progress: LiveProgressDto | None) -> bool:
        """새 전사가 없는지 봅니다. 끝난 회의는 경계를 저장하려면 한 번은 읽어야 해서 새 것이 있다고 봅니다."""
        discovery = candidate.discovery
        if discovery is None:
            return False
        if discovery.meeting_ended:
            return False
        watermark = progress.watermark_sequence if progress is not None else 0
        if not discovery.has_new_since(watermark):
            return True
        tail = self._waiting.get(candidate.note_id)
        return tail is not None and tail.is_waiting(
            watermark, discovery.max_sequence, self._clock()
        )


def discovery_error(
    candidate: DiscoveredNote, progress: LiveProgressDto | None
) -> LiveContractError | None:
    """목록 줄이 저장한 경계와 어긋나면 그 오류를 돌려줍니다."""
    if candidate.discovery is None:
        return None
    try:
        validate_stored_boundary(candidate.discovery, progress)
    except LiveContractError as error:
        return error
    return None
