"""안건 thread 의 걸음들을 담습니다. 실패는 다시 할 것과 소비할 것으로 가릅니다.

다시 할 실패는 올려서 그 실행을 밀린 채 남기고, 그 밖의 실패는 빈 결과로 바꿔 커서를 전진시킵니다.
"""

import logging

from heymoa.application.dto.agendas import ApplyStepDto, DueNoteDto, NoteAgendasDto, SettleStepDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.agendas import (
    LinkQueue,
    NoteAgendasError,
    NoteAgendasRejectedError,
    NoteMeetingEndedError,
)
from heymoa.application.interfaces.live.errors import LiveRetryableError
from heymoa.application.interfaces.storage import StorageTimeoutError, StorageUnavailableError
from heymoa.application.policies.agendas import AgendaSettlePolicy
from heymoa.application.services.agendas.live_settlement import LiveAgendaSettlement

__all__ = ["AgendaLinkSteps", "is_retryable"]

logger = logging.getLogger(__name__)


class AgendaLinkSteps:
    def __init__(
        self, settlement: LiveAgendaSettlement, queue: LinkQueue, policy: AgendaSettlePolicy
    ) -> None:
        self._settlement = settlement
        self._queue = queue
        self._policy = policy

    async def settle(self, note: DueNoteDto) -> SettleStepDto:
        """안건을 확정합니다.

        Returns:
            확정 결과입니다. 다시 할 실패가 아닌 실패면 소비한 오류 종류와 빈 결과입니다.
        """
        if note.ended:
            return await self._settle_closing(note)
        try:
            return SettleStepDto(await self._settlement.settle(note))
        except Exception as error:
            if is_retryable(error):
                raise
            logger.warning(
                "회의 중 안건 확정 실패: note_id=%s error_type=%s",
                note.note_id,
                type(error).__name__,
            )
            return SettleStepDto(None, type(error).__name__)

    async def _settle_closing(self, note: DueNoteDto) -> SettleStepDto:
        """회의 끝 마무리 확정을 합니다. 실패는 다시 하지 않고 소비합니다."""
        try:
            return SettleStepDto(await self._settlement.settle_closing(note))
        except Exception as error:  # noqa: BLE001
            logger.warning(
                "회의 끝 안건 확정 실패: note_id=%s error_type=%s",
                note.note_id,
                type(error).__name__,
            )
            return SettleStepDto(None, type(error).__name__)

    async def hold_claim(self, note_id: Tsid, owner: Tsid) -> bool:
        """적용 직전에 담당이 아직 내 것인지 보고 기한을 늘립니다.

        Returns:
            담당을 잃었으면 False 입니다.
        """
        return await self._queue.extend_claim(note_id, owner, self._policy.lease_seconds)

    async def apply(self, note_id: Tsid, agendas: NoteAgendasDto) -> ApplyStepDto:
        """안건을 server 에 씁니다. 회의 뒤 안건이 이미 쓰였으면 적용 없음으로, 거절은 소비로 처리합니다."""
        try:
            await self._settlement.apply(note_id, agendas)
        except NoteMeetingEndedError:
            return ApplyStepDto(applied=False)
        except Exception as error:
            if is_retryable(error):
                raise
            logger.warning(
                "회의 중 안건 쓰기 실패: note_id=%s error_type=%s", note_id, type(error).__name__
            )
            return ApplyStepDto(applied=False, consumed=type(error).__name__)
        return ApplyStepDto(applied=True)

    async def advance(self, note_id: Tsid, batches: int) -> None:
        """안건 커서를 이번 구간 끝으로 옮깁니다."""
        await self._queue.mark_settled_batches(note_id, batches)


def is_retryable(error: Exception) -> bool:
    """다시 하면 결과가 달라질 실패인지 봅니다. 거절은 같은 요청에 같은 답이 오므로 아닙니다."""
    if isinstance(error, NoteAgendasRejectedError):
        return False
    return isinstance(
        error, (NoteAgendasError, LiveRetryableError, StorageUnavailableError, StorageTimeoutError)
    )
