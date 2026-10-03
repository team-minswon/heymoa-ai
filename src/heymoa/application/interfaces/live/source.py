from abc import ABC, abstractmethod

from heymoa.application.dto.live.dispatch import MeetingDiscoveryDto
from heymoa.application.dto.live.segments import SegmentPageDto
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["LiveSource"]


class LiveSource(ABC):
    @abstractmethod
    async def discover_meetings(
        self, following: tuple[Tsid, ...] = ()
    ) -> tuple[MeetingDiscoveryDto, ...]:
        """녹음 중이거나 막 끝난 회의입니다. `following` 은 그 밖이어도 상태를 받습니다.

        옛 server 는 `following` 을 모르고 버립니다. 그래서 빠진 회의가 끝났다는 뜻은 아닙니다.
        """

    @abstractmethod
    async def load_segments(self, note_id: Tsid, *, after_sequence: int) -> SegmentPageDto: ...
