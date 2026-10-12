"""회의 중 확정을 할 때가 된 회의를 주기로 집어, 회의마다 한 태스크만 확정하게 합니다."""

import asyncio
import logging
from dataclasses import dataclass
from enum import Enum, auto

from heymoa.application.dto.agendas import DueNoteDto
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.interfaces.agendas import (
    AgendaSettleQueue,
    NoteAgendasError,
    NoteMeetingEndedError,
)
from heymoa.application.policies.agendas import AgendaSettlePolicy
from heymoa.application.services.agendas.live_settlement import LiveAgendaSettlement

__all__ = ["AgendaTickReport", "LiveAgendaSettleService"]

logger = logging.getLogger(__name__)

_NOTES_PER_TICK = 8
"""한 tick 에 집어 함께 확정하는 회의 수입니다. 확정은 회의당 2~3분에 한 번이라 동시 회의 수보다 넉넉하면 됩니다."""


class _Outcome(Enum):
    SETTLED = auto()
    FAILED = auto()
    TAKEN = auto()
    """다른 태스크가 맡고 있습니다."""


@dataclass(frozen=True, slots=True)
class AgendaTickReport:
    due: int
    settled: int
    failed: int


class LiveAgendaSettleService:
    def __init__(
        self,
        settlement: LiveAgendaSettlement,
        queue: AgendaSettleQueue,
        policy: AgendaSettlePolicy,
    ) -> None:
        self._settlement = settlement
        self._queue = queue
        self._policy = policy

    async def tick(self) -> AgendaTickReport:
        due = await self._queue.find_due_notes(self._policy.every_batches, _NOTES_PER_TICK)
        outcomes = await asyncio.gather(*(self._settle(note) for note in due))
        settled = outcomes.count(_Outcome.SETTLED)
        return AgendaTickReport(len(due), settled, outcomes.count(_Outcome.FAILED))

    async def _settle(self, note: DueNoteDto) -> _Outcome:
        """회의 하나를 맡아 확정합니다. 한 회의가 느려도 같은 tick 의 다른 회의를 기다리게 하지 않습니다.

        끝난 시도는 성패와 무관하게 묶음 수를 남깁니다 — 남기지 않으면 server 가 쓰기를 거절하는 동안 tick
        마다 같은 회의의 확정 호출을 다시 냅니다. 다음 확정은 묶음이 더 쌓인 뒤입니다.
        """
        owner = new_tsid()
        if not await self._queue.claim(note.note_id, owner, self._policy.lease_seconds):
            return _Outcome.TAKEN
        try:
            await self._settlement.settle_note(note)
            return _Outcome.SETTLED
        except NoteMeetingEndedError:
            return _Outcome.SETTLED
        except NoteAgendasError as error:
            logger.warning("회의 중 안건 쓰기 실패: note_id=%s error=%s", note.note_id, error)
            return _Outcome.FAILED
        except Exception:  # noqa: BLE001 — 회의 하나의 실패가 같은 tick 의 다른 회의를 막지 않습니다
            logger.exception("회의 중 안건 확정 실패: note_id=%s", note.note_id)
            return _Outcome.FAILED
        finally:
            await self._release(note, owner)

    async def _release(self, note: DueNoteDto, owner: Tsid) -> None:
        """묶음 수를 남기고 담당을 놓습니다. 저장 실패는 남기기만 하고 다른 회의로 넘어갑니다.

        담당은 만료되면 다른 태스크가 넘겨받으므로, 놓지 못해도 회의가 영영 묶이지 않습니다.
        """
        try:
            await self._queue.mark_settled_batches(note.note_id, note.processed_batches)
            await self._queue.unclaim(note.note_id, owner)
        except Exception:  # noqa: BLE001 — 회의 하나의 저장 실패가 tick 을 멈추지 않습니다
            logger.exception("회의 중 안건 확정 마무리 실패: note_id=%s", note.note_id)
