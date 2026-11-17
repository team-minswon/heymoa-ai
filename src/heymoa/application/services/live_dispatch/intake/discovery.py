import logging
from collections.abc import Callable
from dataclasses import dataclass

from heymoa.application.dto.live.dispatch import LiveProgressDto, MeetingDiscoveryDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.errors import (
    LiveAuthError,
    LiveContractError,
    LiveRetryableError,
)
from heymoa.application.interfaces.live.progress import LiveProgressRepository
from heymoa.application.interfaces.live.source import LiveSource
from heymoa.application.services.live_dispatch.validation import validate_discovery

logger = logging.getLogger(__name__)

type FailureLog = Callable[[str, Exception | None], None]
"""discovery 실패를 어떻게 낼지입니다.

**1초마다 도는 루프라 접지 않으면 하루 86,400줄입니다.** 접는 상태는 부르는 쪽이
갖습니다 — 모듈에 두면 인스턴스 사이로 샙니다.
"""


MAX_FOLLOWING = 200
"""server `MAX_FOLLOWED_NOTES` 와 같습니다. 넘치면 최근 것부터 나눠 한 tick 에 여러 번 묻습니다."""


@dataclass(frozen=True, slots=True)
class DiscoveredNote:
    note_id: Tsid
    discovery: MeetingDiscoveryDto | None
    """`None` 이면 목록이 답하지 못한 회의라 `/transcript` 로 직접 묻습니다."""

    def is_open_after_boundary(self, progress: LiveProgressDto | None) -> bool:
        """경계를 저장했는데 목록은 안 끝났다고 합니다. 걸러서 넘기면 계약 위반을 삼킵니다."""
        return (
            progress is not None
            and progress.boundary_sequence is not None
            and self.discovery is not None
            and not self.discovery.meeting_ended
        )


@dataclass(frozen=True, slots=True)
class Discovery:
    """이번 tick 이 볼 회의와, 목록을 읽다 삼킨 실패입니다."""

    notes: tuple[DiscoveredNote, ...]
    error_type: str | None


async def discover_notes(
    source: LiveSource,
    repository: LiveProgressRepository,
    log: FailureLog,
) -> Discovery | None:
    """이번 tick 이 볼 회의입니다 — 서버가 진행 중이라는 것과 우리 진행이 밀린 것의 합집합입니다."""
    pending = await repository.find_pending_note_ids()
    discovered = await _discover(source, pending, log)
    if discovered is None:
        return None
    discoveries, malformed, error_type = discovered
    by_note: dict[Tsid, DiscoveredNote] = {}
    for discovery in discoveries:
        note_id = discovery.note_id
        by_note.setdefault(note_id, DiscoveredNote(note_id, discovery))
    for note_id in (*pending, *malformed):
        by_note.setdefault(note_id, DiscoveredNote(note_id, None))
    return Discovery(tuple(by_note.values()), error_type)


async def _discover(
    source: LiveSource, pending: tuple[Tsid, ...], log: FailureLog
) -> tuple[tuple[MeetingDiscoveryDto, ...], tuple[Tsid, ...], str | None] | None:
    """목록을 읽습니다. 모양이 어긋난 회의 줄은 버리고 그 회의를 따로 돌려줍니다.

    한 회의의 줄 하나로 tick 전체를 건너뛰면 모든 회의가 멈춥니다. 버린 회의는 목록이 답하지 못한
    회의처럼 `/transcript` 로 직접 봅니다.
    """
    discoveries: list[MeetingDiscoveryDto] = []
    malformed: dict[Tsid, LiveContractError] = {}
    remaining = pending
    try:
        while True:
            chunk, remaining = remaining[-MAX_FOLLOWING:], remaining[:-MAX_FOLLOWING]
            received = await source.discover_meetings(chunk)
            for discovery in received:
                try:
                    validate_discovery(discovery)
                except LiveContractError as error:
                    malformed[discovery.note_id] = error
                    continue
                discoveries.append(discovery)
            answered = {discovery.note_id for discovery in received}
            remaining = tuple(note_id for note_id in remaining if note_id not in answered)
            if not remaining:
                break
        if malformed:
            first = next(iter(malformed.values()))
            log("실시간 discovery 의 회의 줄이 계약과 달라 그 회의는 전사로 직접 봅니다", first)
            return tuple(discoveries), tuple(malformed), type(first).__name__
        log("", None)
        return tuple(discoveries), (), None
    except LiveRetryableError as error:
        log("실시간 discovery 실패를 격리했습니다", error)
        return tuple(discoveries), tuple(malformed), type(error).__name__
    except (LiveAuthError, LiveContractError, ValueError) as error:
        log("실시간 discovery 계약 위반으로 주기를 중단했습니다", error)
        return None
