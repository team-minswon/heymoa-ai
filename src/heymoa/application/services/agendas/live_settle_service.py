"""회의 중 확정을 할 때가 된 회의를 주기로 집어, 회의마다 한 태스크만 확정하게 합니다."""

import asyncio
import logging
import time
from dataclasses import dataclass

from heymoa.application.dto.agendas import DueNoteDto
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.interfaces.agendas import (
    AgendaSettleQueue,
    NoteAgendasError,
    NoteAgendasRejectedError,
    NoteMeetingEndedError,
)
from heymoa.application.interfaces.live.errors import LiveRetryableError
from heymoa.application.policies.agendas import AgendaSettlePolicy
from heymoa.application.services.agendas.live_settlement import LiveAgendaSettlement

__all__ = ["AgendaTickReport", "LiveAgendaSettleService"]

logger = logging.getLogger(__name__)

_NOTES_PER_TICK = 8
"""한 tick 에 집어 함께 확정하는 회의 수입니다. 확정은 회의당 2~3분에 한 번이라 동시 회의 수보다 넉넉하면 됩니다."""


@dataclass(frozen=True, slots=True)
class AgendaTickReport:
    due: int
    settled: int
    failures: tuple[str, ...]
    """실패한 회의마다 오류 종류입니다."""
    elapsed_ms: float


@dataclass(frozen=True, slots=True)
class _Outcome:
    settled: bool = False
    error_type: str | None = None


_TAKEN = _Outcome()
"""다른 태스크가 맡고 있습니다."""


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
        started = time.monotonic()
        due = await self._queue.find_due_notes(self._policy.every_batches, _NOTES_PER_TICK)
        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(self._settle(note)) for note in due]
        outcomes = [task.result() for task in tasks]
        return AgendaTickReport(
            due=len(due),
            settled=sum(o.settled for o in outcomes),
            failures=tuple(o.error_type for o in outcomes if o.error_type is not None),
            elapsed_ms=(time.monotonic() - started) * 1000,
        )

    async def _settle(self, note: DueNoteDto) -> _Outcome:
        """회의 하나를 맡아 확정합니다. 한 회의가 느려도 같은 tick 의 다른 회의를 기다리게 하지 않습니다.

        server 일시 장애(안건 행·스냅숏·전사)면 묶음 수를 남기지 않고 담당도 놓지 않습니다. 담당이 만료되면 다음 tick 이 다시
        집어서, 장애 동안 tick 마다 확정 호출을 다시 내지 않으면서도 그 회의를 놓치지 않습니다. 거절이나 그 밖의
        실패는 다시 해도 같으므로 묶음 수를 남기고 다음 확정은 묶음이 더 쌓인 뒤입니다.
        """
        owner = new_tsid()
        try:
            taken = await self._queue.claim(note.note_id, owner, self._policy.lease_seconds)
        except Exception as error:  # noqa: BLE001 — 회의 하나의 담당 실패가 같은 tick 의 다른 회의를 막지 않습니다
            logger.warning("회의 중 안건 담당 잡기 실패: note_id=%s error=%s", note.note_id, error)
            return _Outcome(error_type=type(error).__name__)
        if not taken:
            return _TAKEN
        try:
            await self._settlement.settle_note(note)
        except NoteMeetingEndedError:
            pass
        except NoteAgendasRejectedError as error:
            logger.warning("회의 중 안건 쓰기 거절: note_id=%s error=%s", note.note_id, error)
            await self._release(note, owner)
            return _Outcome(error_type=type(error).__name__)
        except (NoteAgendasError, LiveRetryableError) as error:
            logger.warning(
                "회의 중 안건 읽기·쓰기 일시 실패: note_id=%s error=%s", note.note_id, error
            )
            return _Outcome(error_type=type(error).__name__)
        except Exception as error:  # noqa: BLE001 — 회의 하나의 실패가 같은 tick 의 다른 회의를 막지 않습니다
            logger.exception("회의 중 안건 확정 실패: note_id=%s", note.note_id)
            await self._release(note, owner)
            return _Outcome(error_type=type(error).__name__)
        # 쓴 뒤 취소돼도 묶음 수는 끝까지 남겨야 같은 묶음을 다시 확정하지 않습니다
        release = asyncio.ensure_future(self._release(note, owner))
        try:
            await asyncio.shield(release)
        except asyncio.CancelledError:
            await release
            raise
        return _Outcome(settled=True)

    async def _release(self, note: DueNoteDto, owner: Tsid) -> None:
        """묶음 수를 남기고 담당을 놓습니다. 저장 실패는 남기기만 하고 다른 회의로 넘어갑니다.

        담당은 만료되면 다른 태스크가 넘겨받으므로, 놓지 못해도 회의가 영영 묶이지 않습니다.
        """
        try:
            await self._queue.mark_settled_batches(note.note_id, note.processed_batches)
            await self._queue.unclaim(note.note_id, owner)
        except Exception:  # noqa: BLE001 — 회의 하나의 저장 실패가 tick 을 멈추지 않습니다
            logger.exception("회의 중 안건 확정 마무리 실패: note_id=%s", note.note_id)
