"""회의 중 연결(안건 ∥ 관계)을 할 차례인 회의를 주기로 집어, 회의마다 한 태스크만 돌리게 합니다(APP-924).

회의마다 담당을 한 번 잡고, 할 차례인 thread 를 병렬로 돌린 뒤 놓습니다. 한 thread 가 실패해도 다른 thread 는
끝까지 돕니다. 다시 할 실패가 있으면 담당을 쥔 채 돌아가, 만료가 곧 다시 시도까지의 간격이 됩니다. end 가 찍힌
회의는 주기와 무관하게 남은 구간을 마무리하고 두 thread 를 지웁니다.
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from heymoa.application.dto.agendas import DueNoteDto, LinkRunDto
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.interfaces.agendas import LinkQueue, LinkThreads
from heymoa.application.policies.agendas import AgendaSettlePolicy

__all__ = ["LinkTickReport", "LiveLinkService"]

logger = logging.getLogger(__name__)

_NOTES_PER_TICK = 8
"""한 tick 에 집어 함께 연결하는 회의 수입니다. 연결은 회의당 1~2분에 한 번이라 동시 회의 수보다 넉넉하면 됩니다."""


@dataclass(frozen=True, slots=True)
class LinkTickReport:
    due: int
    agenda_runs: int
    relation_runs: int
    closed: int
    """회의 끝 마무리를 마친 회의 수입니다."""
    failures: tuple[str, ...]
    """실패한 thread 마다 `agenda:오류 종류` · `relation:오류 종류` 입니다."""
    elapsed_ms: float


@dataclass(frozen=True, slots=True)
class _Outcome:
    agenda_ran: bool = False
    relation_ran: bool = False
    closed: bool = False
    failures: tuple[str, ...] = ()


class LiveLinkService:
    def __init__(self, queue: LinkQueue, threads: LinkThreads, policy: AgendaSettlePolicy) -> None:
        self._queue = queue
        self._threads = threads
        self._policy = policy

    async def tick(self) -> LinkTickReport:
        started = time.monotonic()
        policy = self._policy
        due = await self._queue.find_due_notes(
            policy.every_batches, policy.relation_every_batches, _NOTES_PER_TICK
        )
        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(self._link(note)) for note in due]
        outcomes = [task.result() for task in tasks]
        return LinkTickReport(
            due=len(due),
            agenda_runs=sum(o.agenda_ran for o in outcomes),
            relation_runs=sum(o.relation_ran for o in outcomes),
            closed=sum(o.closed for o in outcomes),
            failures=tuple(f for o in outcomes for f in o.failures),
            elapsed_ms=(time.monotonic() - started) * 1000,
        )

    async def _link(self, note: DueNoteDto) -> _Outcome:
        owner = new_tsid()
        try:
            if not await self._queue.claim(note.note_id, owner, self._policy.lease_seconds):
                return _Outcome()
        except Exception as error:  # noqa: BLE001 — 회의 하나의 실패가 같은 tick 의 다른 회의를 막지 않습니다
            return _Outcome(failures=(f"claim:{type(error).__name__}",))
        runs = self._due_runs(note, owner)
        results = await asyncio.gather(*runs.values(), return_exceptions=True)
        failures = tuple(
            f"{name}:{type(result).__name__}"
            for name, result in zip(runs, results, strict=True)
            if isinstance(result, BaseException)
        )
        for failure in failures:
            logger.warning("회의 중 연결 실패: note_id=%s %s", note.note_id, failure)
        closed = note.ended and not failures and await self._close(note.note_id)
        if not failures:
            await asyncio.shield(self._release(note.note_id, owner))
        return _Outcome("agenda" in runs, "relation" in runs, closed, failures)

    def _due_runs(self, note: DueNoteDto, owner: Tsid) -> dict[str, Awaitable[LinkRunDto]]:
        """할 차례인 thread 의 실행입니다. 안건과 관계는 서로를 기다리지 않습니다."""
        policy = self._policy
        due: dict[str, Callable[[DueNoteDto, Tsid], Awaitable[LinkRunDto]]] = {}
        if note.is_agenda_due(policy.every_batches):
            due["agenda"] = self._threads.run_agendas
        if note.is_relation_due(policy.relation_every_batches):
            due["relation"] = self._threads.run_relations
        return {name: run(note, owner) for name, run in due.items()}

    async def _close(self, note_id: Tsid) -> bool:
        """끝난 회의의 두 thread 를 지우고 마무리를 남깁니다. 실패하면 다음 tick 이 다시 합니다."""
        try:
            await self._threads.delete_threads(note_id)
            await self._queue.mark_closed(note_id)
        except Exception:  # noqa: BLE001 — 마무리 실패는 다음 tick 이 다시 합니다
            logger.exception("회의 끝 연결 마무리 실패: note_id=%s", note_id)
            return False
        return True

    async def _release(self, note_id: Tsid, owner: Tsid) -> None:
        try:
            await self._queue.unclaim(note_id, owner)
        except Exception:  # noqa: BLE001 — 담당은 만료되면 다른 태스크가 넘겨받습니다
            logger.exception("회의 중 연결 담당 놓기 실패: note_id=%s", note_id)
