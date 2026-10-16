"""안건 thread 의 걸음들입니다. 그래프 노드가 하나씩 부르고, 실패를 다시 할 것과 소비할 것으로 가릅니다.

다시 할 실패는 올려서 그 실행을 밀린 채 남기고, 다음 트리거가 같은 결과로 이어 돌립니다. 그 밖의 실패는
빈 결과로 바꿔 커서를 전진시킵니다 — 같은 요청에 같은 답이 오는 실패를 매 tick 다시 부르지 않습니다.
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
        """확정합니다. 다시 할 실패는 올리고, 그 밖의 실패는 소비한 오류 종류와 빈 결과입니다."""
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
        """회의 끝 마무리입니다. 실패는 다시 하지 않고 소비합니다.

        긴 회의의 전사 전체가 시한을 넘기면 다시 해도 매번 넘깁니다. 소비하면 회의 뒤 확정이 회의 중 마지막
        확정에서 남은 명제를 붙입니다(지금 동작).
        """
        try:
            return SettleStepDto(await self._settlement.settle_closing(note))
        except Exception as error:  # noqa: BLE001 — 끝 마무리 실패는 회의 뒤 확정이 받칩니다
            logger.warning(
                "회의 끝 안건 확정 실패: note_id=%s error_type=%s",
                note.note_id,
                type(error).__name__,
            )
            return SettleStepDto(None, type(error).__name__)

    async def hold_claim(self, note_id: Tsid, owner: Tsid) -> bool:
        """적용 직전에 담당이 아직 내 것인지 보고 기한을 늘립니다. 잃었으면 거짓입니다."""
        return await self._queue.extend_claim(note_id, owner, self._policy.lease_seconds)

    async def apply(self, note_id: Tsid, agendas: NoteAgendasDto) -> ApplyStepDto:
        """server 에 씁니다. 회의 뒤 안건이 이미 쓰였으면 실패가 아니라 적용 없음이고, 거절은 소비합니다."""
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
    """다시 하면 달라질 실패입니다. 거절은 server 가 같은 요청에 같은 답을 하므로 아닙니다."""
    if isinstance(error, NoteAgendasRejectedError):
        return False
    return isinstance(
        error, (NoteAgendasError, LiveRetryableError, StorageUnavailableError, StorageTimeoutError)
    )
