from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from heymoa.application.dto.live.dispatch import MeetingDiscovery
from heymoa.application.dto.live.segments import SegmentPage
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.source import LiveSource
from heymoa.application.interfaces.locking import SingleFlight


class RecordingSource(LiveSource):
    def __init__(
        self,
        discoveries: tuple[MeetingDiscovery, ...] = (),
        pages: dict[Tsid, SegmentPage | BaseException] | None = None,
        discovery_error: BaseException | None = None,
    ) -> None:
        self.discoveries = discoveries
        self.pages = pages or {}
        self.discovery_error = discovery_error
        self.discovery_calls = 0
        self.segment_calls: list[tuple[Tsid, int]] = []

    async def discover_meetings(
        self, following: tuple[Tsid, ...] = ()
    ) -> tuple[MeetingDiscovery, ...]:
        self.discovery_calls += 1
        if self.discovery_error is not None:
            raise self.discovery_error
        return self.discoveries

    async def load_segments(self, note_id: Tsid, *, after_sequence: int) -> SegmentPage:
        self.segment_calls.append((note_id, after_sequence))
        page = self.pages[note_id]
        if isinstance(page, BaseException):
            raise page
        return page


class RecordingSingleFlight(SingleFlight):
    def __init__(self) -> None:
        self.calls: list[str] = []

    @asynccontextmanager
    async def claim(self, key: str) -> AsyncGenerator[bool]:
        self.calls.append(key)
        yield True
