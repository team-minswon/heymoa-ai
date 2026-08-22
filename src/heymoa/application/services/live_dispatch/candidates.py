import logging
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


@dataclass(frozen=True, slots=True)
class DispatchCandidate:
    note_id: Tsid
    discovery: MeetingDiscovery | None


async def load_candidates(
    source: LiveSource, repository: LiveProgressRepository
) -> tuple[DispatchCandidate, ...] | None:
    discoveries = await _discover(source)
    if discoveries is None:
        return None
    pending = await repository.pending_note_ids()
    by_note: dict[Tsid, MeetingDiscovery | None] = {}
    for discovery in discoveries:
        by_note.setdefault(discovery.note_id, discovery)
    for note_id in pending:
        by_note.setdefault(note_id, None)
    return tuple(DispatchCandidate(note_id, discovery) for note_id, discovery in by_note.items())


async def _discover(source: LiveSource) -> tuple[MeetingDiscovery, ...] | None:
    try:
        discoveries = await source.discover()
        for discovery in discoveries:
            validate_discovery(discovery)
        return discoveries
    except LiveRetryableError as error:
        logger.warning(
            "실시간 discovery 실패를 격리했습니다: error_type=%s",
            type(error).__name__,
        )
        return ()
    except (LiveAuthError, LiveContractError, ValueError) as error:
        logger.error(
            "실시간 discovery 계약 위반으로 주기를 중단했습니다: error_type=%s",
            type(error).__name__,
        )
        return None
