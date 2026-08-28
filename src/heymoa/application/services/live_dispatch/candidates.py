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


async def load_candidates(
    source: LiveSource, repository: LiveProgressRepository, log: FailureLog
) -> tuple[DispatchCandidate, ...] | None:
    discoveries = await _discover(source, log)
    if discoveries is None:
        return None
    pending = await repository.pending_note_ids()
    by_note: dict[Tsid, MeetingDiscovery | None] = {}
    for discovery in discoveries:
        by_note.setdefault(discovery.note_id, discovery)
    for note_id in pending:
        by_note.setdefault(note_id, None)
    return tuple(DispatchCandidate(note_id, discovery) for note_id, discovery in by_note.items())


async def _discover(source: LiveSource, log: FailureLog) -> tuple[MeetingDiscovery, ...] | None:
    try:
        discoveries = await source.discover()
        for discovery in discoveries:
            validate_discovery(discovery)
        log("", None)
        return discoveries
    except LiveRetryableError as error:
        log("실시간 discovery 실패를 격리했습니다", error)
        return ()
    except (LiveAuthError, LiveContractError, ValueError) as error:
        log("실시간 discovery 계약 위반으로 주기를 중단했습니다", error)
        return None
