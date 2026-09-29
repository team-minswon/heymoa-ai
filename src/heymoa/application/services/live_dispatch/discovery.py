import logging
from collections.abc import Callable
from dataclasses import dataclass

from heymoa.application.dto.live.dispatch import MeetingDiscovery
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.errors import (
    LiveAuthError,
    LiveContractError,
    LiveRetryableError,
)
from heymoa.application.interfaces.live.events import LiveEvents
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
    discovery: MeetingDiscovery | None
    """`None` 이면 목록이 답하지 못한 회의라 `/transcript` 로 직접 묻습니다."""
    republished: bool = False
    """스트림에 이 회의의 사건이 남아 있습니다. 잠그기 전에 거르지 않습니다."""


@dataclass(frozen=True, slots=True)
class Discovery:
    """이번 tick 이 볼 회의와, 목록을 읽다 삼킨 실패입니다."""

    notes: tuple[DiscoveredNote, ...]
    error_type: str | None


async def discover_notes(
    source: LiveSource,
    repository: LiveProgressRepository,
    events: LiveEvents | None,
    log: FailureLog,
    stream_log: FailureLog,
) -> Discovery | None:
    """이번 tick 이 볼 회의입니다 — 서버가 진행 중이라는 것, 우리 진행이 밀린 것, 다시 넣은
    전사가 남았을 수 있는 것의 합집합입니다."""
    pending = await repository.pending_note_ids()
    discovered = await _discover(source, pending, log)
    if discovered is None:
        return None
    discoveries, error_type = discovered
    republished = await _republished(events, stream_log)
    streamed = set(republished)
    by_note: dict[Tsid, DiscoveredNote] = {}
    for discovery in discoveries:
        note_id = discovery.note_id
        by_note.setdefault(
            note_id, DiscoveredNote(note_id, discovery, republished=note_id in streamed)
        )
    for note_id in (*pending, *republished):
        by_note.setdefault(note_id, DiscoveredNote(note_id, None, republished=note_id in streamed))
    return Discovery(tuple(by_note.values()), error_type)


async def _republished(events: LiveEvents | None, log: FailureLog) -> tuple[Tsid, ...]:
    """스트림이 죽어도 발견은 서버 목록과 우리 진행으로 돕니다."""
    if events is None:
        return ()
    try:
        republished = await events.pending_note_ids()
    except Exception as error:  # noqa: BLE001
        log("다시 넣은 전사의 회의 목록을 못 읽었습니다", error)
        return ()
    log("", None)
    return republished


async def _discover(
    source: LiveSource, pending: tuple[Tsid, ...], log: FailureLog
) -> tuple[tuple[MeetingDiscovery, ...], str | None] | None:
    discoveries: tuple[MeetingDiscovery, ...] = ()
    remaining = pending
    try:
        while True:
            chunk, remaining = remaining[-MAX_FOLLOWING:], remaining[:-MAX_FOLLOWING]
            received = await source.discover_meetings(chunk)
            for discovery in received:
                validate_discovery(discovery)
            discoveries += received
            answered = {discovery.note_id for discovery in received}
            remaining = tuple(note_id for note_id in remaining if note_id not in answered)
            if not remaining:
                break
        log("", None)
        return discoveries, None
    except LiveRetryableError as error:
        log("실시간 discovery 실패를 격리했습니다", error)
        return discoveries, type(error).__name__
    except (LiveAuthError, LiveContractError, ValueError) as error:
        log("실시간 discovery 계약 위반으로 주기를 중단했습니다", error)
        return None
