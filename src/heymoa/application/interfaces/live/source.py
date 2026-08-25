from abc import ABC, abstractmethod

from heymoa.application.dto.live_dispatch import MeetingDiscovery, SegmentPage
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["LiveSource"]


class LiveSource(ABC):
    @abstractmethod
    async def discover(self) -> tuple[MeetingDiscovery, ...]: ...

    @abstractmethod
    async def segments(self, note_id: Tsid, *, after_sequence: int) -> SegmentPage: ...
