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
        """녹음 중이거나 막 끝난 회의를 돌려줍니다.

        Args:
            following: 그 밖이어도 상태를 받을 회의입니다. 이 값을 모르는 server 는 버리므로, 결과에서
                빠졌다고 끝난 회의는 아닙니다.
        """

    @abstractmethod
    async def load_segments(self, note_id: Tsid, *, after_sequence: int) -> SegmentPageDto: ...
