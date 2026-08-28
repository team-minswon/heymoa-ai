import logging
from collections.abc import Callable
from dataclasses import dataclass

from heymoa.application.dto.live_dispatch import MeetingDiscovery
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


@dataclass(frozen=True, slots=True)
class DispatchCandidate:
    note_id: Tsid
    discovery: MeetingDiscovery | None


@dataclass(frozen=True, slots=True)
class DiscoveredCandidates:
    """이번 tick 이 볼 회의와, 목록을 읽다 삼킨 실패입니다."""

    candidates: tuple[DispatchCandidate, ...]
    error_type: str | None


async def load_candidates(
    source: LiveSource, repository: LiveProgressRepository, log: FailureLog
) -> DiscoveredCandidates | None:
    discovered = await _discover(source, log)
    if discovered is None:
        return None
    discoveries, error_type = discovered
    pending = await repository.pending_note_ids()
    by_note: dict[Tsid, MeetingDiscovery | None] = {}
    for discovery in discoveries:
        by_note.setdefault(discovery.note_id, discovery)
    for note_id in pending:
        by_note.setdefault(note_id, None)
    return DiscoveredCandidates(
        tuple(DispatchCandidate(note_id, discovery) for note_id, discovery in by_note.items()),
        error_type,
    )


async def _discover(
    source: LiveSource, log: FailureLog
) -> tuple[tuple[MeetingDiscovery, ...], str | None] | None:
    try:
        discoveries = await source.discover()
        for discovery in discoveries:
            validate_discovery(discovery)
        log("", None)
        return discoveries, None
    except LiveRetryableError as error:
        log("실시간 discovery 실패를 격리했습니다", error)
        return (), type(error).__name__
    except (LiveAuthError, LiveContractError, ValueError) as error:
        log("실시간 discovery 계약 위반으로 주기를 중단했습니다", error)
        return None
