"""회의 중 연결(안건 ∥ 관계)을 할 차례인 회의를 주기로 집어, 회의마다 한 태스크만 돌리게 합니다(APP-924).

회의마다 담당을 한 번 잡고, 할 차례인 thread 를 병렬로 돌린 뒤 놓습니다. 한 thread 가 실패해도 다른 thread 는
끝까지 돕니다. 다시 할 실패가 있으면 담당을 쥔 채 돌아가, 만료가 곧 다시 시도까지의 간격이 됩니다. end 가 찍힌
회의는 주기와 무관하게 남은 구간을 마무리하고 두 thread 를 지웁니다.
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass
from functools import partial
from typing import Any

import anyio

from heymoa.application.dto.agendas import DueNoteDto, LinkRunDto
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.interfaces.agendas import LinkQueue, LinkStepError, LinkThreads
from heymoa.application.policies.agendas import AgendaSettlePolicy
from heymoa.application.services.run_claims import let_go
from heymoa.application.services.task_groups import unwrap_error

__all__ = ["LinkTickReport", "LiveLinkService", "ThreadRunReport"]

logger = logging.getLogger(__name__)

type _Run = Callable[[DueNoteDto, Tsid], Awaitable[LinkRunDto]]

_NOTES_PER_TICK = 8
"""한 tick 에 집어 함께 연결하는 회의 수입니다. 연결은 회의당 1~2분에 한 번이라 동시 회의 수보다 넉넉하면 됩니다."""


@dataclass(frozen=True, slots=True)
class ThreadRunReport:
    """thread 하나를 한 번 돌린 결과입니다. 관측이 thread 별로 어디서 멈췄는지를 가릅니다."""

    thread: str
    """`agenda` · `relation`."""
    lag_batches: int
    """돌기 전 커서 뒤로 쌓인 처리 묶음 수입니다. 계속 늘면 그 thread 가 멈춘 것입니다."""
    resumed: bool = False
    applied: bool = False
    lost_claim: bool = False
    consumed: str | None = None
    """소비하고 넘어간 실패입니다. 커서는 전진했으므로 마무리를 막지 않습니다."""
    error_type: str | None = None
    """다시 할 실패입니다. thread 가 밀린 채 남습니다."""
    failed_step: str | None = None
    """다시 할 실패가 난 걸음입니다. 호출(settle·link)과 적용(apply)을 가릅니다."""

    def is_unfinished(self) -> bool:
        """이번 구간을 끝내지 못했나입니다. 그러면 회의 끝 마무리와 담당 놓기를 하지 않습니다."""
        return self.error_type is not None or self.lost_claim


@dataclass(frozen=True, slots=True)
class LinkTickReport:
    due: int
    runs: tuple[ThreadRunReport, ...]
    closed: int
    """회의 끝 마무리를 마친 회의 수입니다."""
    failures: tuple[str, ...]
    """thread 밖 실패(`claim:오류 종류` · `close:오류 종류`)입니다. thread 의 실패는 `runs` 에 있습니다."""
    elapsed_ms: float


@dataclass(frozen=True, slots=True)
class _Outcome:
    runs: tuple[ThreadRunReport, ...] = ()
    closed: bool = False
    failures: tuple[str, ...] = ()


class LiveLinkService:
    def __init__(
        self,
        queue: LinkQueue,
        threads: LinkThreads,
        policy: AgendaSettlePolicy,
        *,
        relations_enabled: bool = True,
    ) -> None:
        """
        Args:
            relations_enabled: 관계 스위치(`LIVE_RELATIONS_ENABLED`)입니다. 꺼지면 회의 끝에서도 관계 thread 를
                돌리지 않습니다.
        """
        self._queue = queue
        self._threads = threads
        self._policy = policy
        self._relations_enabled = relations_enabled

    async def tick(self) -> LinkTickReport:
        started = time.monotonic()
        policy = self._policy
        relation_every = policy.relation_every_batches if self._relations_enabled else None
        due = await self._queue.find_due_notes(
            policy.every_batches, relation_every, _NOTES_PER_TICK
        )
        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(self._link(note)) for note in due]
        outcomes = [task.result() for task in tasks]
        return LinkTickReport(
            due=len(due),
            runs=tuple(run for o in outcomes for run in o.runs),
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
        try:
            return await self._link_claimed(note, owner)
        except asyncio.CancelledError:
            # 종료로 끊겼습니다. 놓지 않으면 다음 태스크가 `lease_seconds` 를 기다립니다. 끊긴 쪽이 뒤늦게 남기는
            # checkpoint 기록은 담당 확인(`link_fence`)이 거절하므로 바로 놓아도 넘겨받은 쪽과 겹치지 않습니다.
            await let_go(partial(self._queue.unclaim, note.note_id, owner), note.note_id)
            raise

    async def _link_claimed(self, note: DueNoteDto, owner: Tsid) -> _Outcome:
        runs = await self._run_due(note, owner)
        failed = any(run.is_unfinished() for run in runs)
        close_failure = await self._close(note.note_id) if note.ended and not failed else None
        release_failure = (
            await _until_done(self._release(note.note_id, owner)) if not failed else None
        )
        closed = note.ended and not failed and close_failure is None
        failures = (
            *(() if close_failure is None else (f"close:{close_failure}",)),
            *(() if release_failure is None else (f"release:{release_failure}",)),
        )
        return _Outcome(runs, closed, failures)

    async def _run_due(self, note: DueNoteDto, owner: Tsid) -> tuple[ThreadRunReport, ...]:
        """할 차례인 thread 를 함께 돌립니다. 한 thread 의 실패는 그 thread 의 보고로 남고 다른 thread 를 끊지 않습니다.

        task group 이라 바깥 취소가 오면 두 thread 가 함께 취소되고, checkpoint 저장기의 기록 구간이 그대로 듣습니다.
        """
        due = self._due_runs(note)
        reports: dict[str, ThreadRunReport] = {}
        try:
            async with anyio.create_task_group() as group:
                for name, (run, lag) in due.items():
                    group.start_soon(self._attempt, name, lag, run(note, owner), reports)
        except BaseExceptionGroup as grouped:
            raise unwrap_error(grouped) from None
        return tuple(reports[name] for name in due)

    async def _attempt(
        self,
        name: str,
        lag: int,
        run: Awaitable[LinkRunDto],
        reports: dict[str, ThreadRunReport],
    ) -> None:
        try:
            done = await run
        except LinkStepError as error:
            reports[name] = ThreadRunReport(
                name, lag, error_type=error.error_type, failed_step=error.step
            )
            return
        except Exception as error:  # noqa: BLE001 — 한 thread 의 실패가 다른 thread 를 끊지 않습니다
            reports[name] = ThreadRunReport(name, lag, error_type=type(error).__name__)
            return
        reports[name] = ThreadRunReport(
            name, lag, done.resumed, done.applied, done.lost_claim, done.consumed
        )

    def _due_runs(self, note: DueNoteDto) -> dict[str, tuple[_Run, int]]:
        """할 차례인 thread 의 실행과 그 뒤처진 묶음 수입니다. 안건과 관계는 서로를 기다리지 않습니다."""
        policy = self._policy
        due: dict[str, tuple[_Run, int]] = {}
        if note.is_agenda_due(policy.every_batches):
            lag = note.processed_batches - note.agenda_settled_batches
            due["agenda"] = (self._threads.run_agendas, lag)
        if self._relations_enabled and note.is_relation_due(policy.relation_every_batches):
            lag = note.processed_batches - note.relation_settled_batches
            due["relation"] = (self._threads.run_relations, lag)
        return due

    async def _close(self, note_id: Tsid) -> str | None:
        """끝난 회의의 마무리를 남기고 두 thread 를 지웁니다. 실패하면 오류 종류입니다.

        마무리를 먼저 남깁니다. thread 를 먼저 지운 뒤 마무리 기록이 실패하면 다음 tick 이 같은 회의를 다시 골라
        끝 안건 호출과 쓰기를 되풀이합니다.
        """
        try:
            await self._queue.mark_closed(note_id)
        except Exception as error:  # noqa: BLE001 — 마무리 실패는 다음 tick 이 다시 합니다
            logger.exception("회의 끝 연결 마무리 실패: note_id=%s", note_id)
            return type(error).__name__
        try:
            await self._threads.delete_threads(note_id)
        except Exception as error:  # noqa: BLE001 — 닫힌 회의는 다시 고르지 않으므로 지우지 못한 checkpoint 만 남습니다
            # ponytail: 남은 checkpoint 는 노트 삭제 때만 지워집니다. 쌓이면 닫힌 회의를 훑는 정리를 더합니다
            logger.exception("회의 끝 연결 thread 삭제 실패: note_id=%s", note_id)
            return type(error).__name__
        return None

    async def _release(self, note_id: Tsid, owner: Tsid) -> str | None:
        """담당을 놓습니다. 실패하면 오류 종류이고, 담당은 만료되면 다른 태스크가 넘겨받습니다."""
        try:
            await self._queue.unclaim(note_id, owner)
        except Exception as error:  # noqa: BLE001 — 담당은 만료되면 다른 태스크가 넘겨받습니다
            logger.exception("회의 중 연결 담당 놓기 실패: note_id=%s", note_id)
            return type(error).__name__
        return None


async def _until_done[T](work: Coroutine[Any, Any, T]) -> T:
    """취소가 와도 `work` 를 끝까지 기다린 뒤 취소를 올립니다. 담당을 못 놓으면 다음 인스턴스가 만료까지 기다립니다."""
    task = asyncio.ensure_future(work)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await task
        raise
