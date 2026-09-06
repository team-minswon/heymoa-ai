from abc import ABC, abstractmethod

from heymoa.application.dto.live.dispatch import MeetingDiscovery
from heymoa.application.dto.live.segments import SegmentPage
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["LiveSource"]


class LiveSource(ABC):
    @abstractmethod
    async def discover_meetings(self) -> tuple[MeetingDiscovery, ...]: ...

    @abstractmethod
    async def load_segments(self, note_id: Tsid, *, after_sequence: int) -> SegmentPage: ...
