"""변경이 없는 회의를 덜 묻습니다.

**server 는 회의를 저절로 끝내지 않습니다.** 녹음을 멈추고 아무도 종료를 안 누른 회의는
경계가 영영 안 서서 피드 대상에 남습니다. 그런 회의를 5초마다 묻지 않습니다.

**건너뛰는 상태는 인스턴스마다 따로라 원장을 신호로 씁니다.** 피드 행은 apply 만 만들고
apply 뒤에 watermark 가 오르며, 남이 받으면 커서가 옮겨집니다. 둘 중 하나라도 바뀌었으면
곧바로 묻습니다 — 회의 중 반응 속도는 그대로입니다.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.feed import FeedPosition

__all__ = ["FeedPacing"]


@dataclass(slots=True)
class _Idle:
    seen: tuple[str | None, int, bool]
    gap: int = 0
    """마지막 빈 답 뒤에 건너뛰기로 한 주기 수입니다."""
    skips: int = 0
    """아직 건너뛸 주기 수입니다."""


class FeedPacing:
    def __init__(self, max_idle_skips: int) -> None:
        self._max_idle_skips = max_idle_skips
        self._notes: dict[Tsid, _Idle] = {}

    def select_due(self, positions: Iterable[FeedPosition]) -> tuple[FeedPosition, ...]:
        """이번 주기에 물을 회의입니다. 목록에서 빠진 회의의 상태는 버립니다."""
        notes: dict[Tsid, _Idle] = {}
        due: list[FeedPosition] = []
        for position in positions:
            seen = (position.cursor, position.watermark, position.processed_to_end)
            idle = self._notes.get(position.note_id)
            if idle is None or idle.seen != seen:
                idle = _Idle(seen)
            notes[position.note_id] = idle
            if idle.skips:
                idle.skips -= 1
            else:
                due.append(position)
        self._notes = notes
        return tuple(due)

    def record_empty(self, note_id: Tsid) -> None:
        """다 받았는데 새 것이 없었습니다. 다음 빈 답까지 건너뛰는 주기를 늘립니다."""
        idle = self._notes.get(note_id)
        if idle is not None:
            idle.gap = min(idle.gap * 2 + 1, self._max_idle_skips)
            idle.skips = idle.gap

    def record_active(self, note_id: Tsid) -> None:
        idle = self._notes.get(note_id)
        if idle is not None:
            idle.gap = 0
