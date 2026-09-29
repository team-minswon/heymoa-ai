"""명제 변경 피드를 cycle 밖에서 소비합니다.

**dispatch tick 에 합류시키지 않습니다.** 피드 실패가 그 회의의 분류를 끊으면 안 되고,
8초 예산 안에 피드 왕복을 넣을 이유도 없습니다. 주기가 따로 돌면 실패도 따로 멈춥니다.
"""

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

from heymoa.application.dto.proposal_changes import ProposalChangePage
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.deleted_notes import DeletedNotes
from heymoa.application.interfaces.live.errors import (
    LiveAuthError,
    LiveContractError,
    LiveSnapshotStoppedError,
)
from heymoa.application.interfaces.live.feed import (
    FeedPosition,
    LiveFeedProgress,
    ProposalChangeFeed,
)
from heymoa.application.interfaces.locking import SingleFlight
from heymoa.application.interfaces.proposal_index import ProposalIndex
from heymoa.application.policies.runtime import ProposalChangePolicy
from heymoa.application.services.feed_pacing import FeedPacing
from heymoa.application.services.repeated_failures import (
    RepeatedFailureLog,
    level_by_transience,
)
from heymoa.domain.value_objects.live_dispatch import LaneStatus

__all__ = ["ProposalChangeService", "FeedNoteReport", "FeedTickReport"]

logger = logging.getLogger(__name__)

_DISCOVERY = "discovery"


@dataclass(frozen=True, slots=True)
class FeedNoteReport:
    note_id: Tsid
    drained: int = 0
    embedded: int = 0
    abandoned: int = 0
    """provider 가 결정적으로 거절해 포기한 임베딩 행 수입니다.

    **상시로 뜨면 입력이 계약을 넘고 있다는 신호입니다.** 그 회의는 커버리지가 계속
    거짓이라 회의마다 커터가 전량을 다시 자릅니다.
    """
    drain_completed: bool = False
    """행 수가 상한 미만이라 이번 주기에 밀린 것을 다 받았습니다."""
    backfilled: bool = False
    """커서 없이 처음부터 받았습니다. 재기동 직후가 이 경로입니다."""
    error_type: str | None = None
    lock_missed: bool = False
    """다른 인스턴스가 이 회의를 받고 있어 건너뛰었습니다. 실패가 아닙니다."""
    embedding_pending: bool = False
    """임베딩이 아직 없는 행이 남았습니다. 채운 개수가 0 이어도 빈 회의가 아닙니다."""

    @property
    def is_idle(self) -> bool:
        """다 받았는데 새 것이 없었습니다. 실패와 건너뜀은 비었다고 세지 않습니다."""
        return (
            self.drain_completed
            and not (self.drained or self.embedded or self.abandoned or self.embedding_pending)
            and self.error_type is None
            and not self.lock_missed
        )


@dataclass(frozen=True, slots=True)
class FeedTickReport:
    notes: tuple[FeedNoteReport, ...] = ()
    discovery_error_type: str | None = None
    """활성 회의 목록을 못 읽은 자리입니다. 없으면 DB 장애가 정상 주기로 집계됩니다."""
    elapsed_ms: int = 0
    """주기 하나가 쓴 시간입니다.

    **건수만으로는 느려진 것을 못 봅니다.** 동시 수 상한에 걸린 회의는 앞 회의의 왕복을
    기다리는데, 소비한 행 수는 그대로입니다.
    """


class ProposalChangeService:
    def __init__(
        self,
        feed: ProposalChangeFeed,
        progress: LiveFeedProgress,
        index: ProposalIndex,
        *,
        running: SingleFlight,
        feed_policy: ProposalChangePolicy,
        deleted_notes: DeletedNotes,
        enabled: bool = True,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._feed = feed
        self._deleted = deleted_notes
        self._running = running
        self._pacing = FeedPacing(feed_policy.max_idle_skips)
        self._progress = progress
        self._index = index
        self._enabled = enabled
        self._policy = feed_policy
        self._monotonic = monotonic
        self._isolated = RepeatedFailureLog(
            logger,
            "명제 변경 피드 소비를 격리했습니다",
            level_of=level_by_transience,
            monotonic=monotonic,
            max_keys=feed_policy.max_suppressed,
        )
        # 활성 회의 목록은 우리 DB 라 처음엔 일시 장애로 봅니다. 이어지면 60초에 올라갑니다.
        self._discovery = RepeatedFailureLog(
            logger,
            "명제 변경 피드가 활성 회의를 못 읽었습니다",
            level_of=lambda _: logging.WARNING,
            monotonic=monotonic,
        )

    async def tick(self) -> FeedTickReport:
        if not self._enabled:
            return FeedTickReport()
        started = self._monotonic()
        try:
            positions = await self._progress.load_active_positions()
        except Exception as error:  # noqa: BLE001
            self._discovery.record(_DISCOVERY, error)
            return FeedTickReport(
                discovery_error_type=type(error).__name__, elapsed_ms=self._elapsed(started)
            )
        self._discovery.clear(_DISCOVERY)
        self._isolated.retain(str(position.note_id) for position in positions)
        # **회의를 동시에 돕니다.** 차례로 돌면 한 회의의 임베딩 왕복이 뒤 회의의 커서
        # 전진을 전부 막습니다. 상한은 provider 429 를 피하는 값입니다.
        slots = asyncio.Semaphore(self._policy.max_concurrency)

        async def bounded(position: FeedPosition) -> FeedNoteReport:
            async with slots:
                return await self._drain_note_claimed(position)

        due = self._pacing.select_due(positions)
        reports = await asyncio.gather(*(bounded(position) for position in due))
        self._record_pacing(reports)
        return FeedTickReport(tuple(reports), elapsed_ms=self._elapsed(started))

    def _record_pacing(self, reports: list[FeedNoteReport]) -> None:
        for report in reports:
            if report.is_idle:
                self._pacing.record_empty(report.note_id)
            elif report.error_type is None and not report.lock_missed:
                self._pacing.record_active(report.note_id)

    def _elapsed(self, started: float) -> int:
        return max(0, round((self._monotonic() - started) * 1000))

    async def _drain_note_claimed(self, position: FeedPosition) -> FeedNoteReport:
        """회의 하나의 피드는 한 번에 한 인스턴스만 받습니다.

        **잠금은 주기 하나만 쥡니다.** 인스턴스가 배포로 내려가도 다음 주기에 다른 쪽이
        받습니다. 잠금 연결을 못 얻은 것도 그 회의 하나의 실패로 접습니다.
        """
        try:
            async with self._running.claim(_lock_key(position.note_id)) as claimed:
                if not claimed:
                    return FeedNoteReport(position.note_id, lock_missed=True)
                return await self._drain_note_isolated(position)
        except Exception as error:  # noqa: BLE001
            self._record_isolated(position.note_id, error)
            return _failed_report(position, error)

    async def _drain_note_isolated(self, position: FeedPosition) -> FeedNoteReport:
        """회의 하나의 실패가 뒤 회의로 안 번지게 합니다.

        **오류 처리 자체가 실패하는 자리가 있습니다.** `_drain_note` 안에서 lane 을
        세우거나 피드를 멈추다가 원장이 죽으면 그것이 tick 까지 빠져나가 뒤 회의들이
        통째로 굶습니다.
        """
        try:
            return await self._drain_note(position)
        except Exception as error:  # noqa: BLE001
            self._record_isolated(position.note_id, error)
            return _failed_report(position, error)

    async def _drain_note(self, position: FeedPosition) -> FeedNoteReport:
        """회의 하나를 끝까지 봅니다. **실패는 여기서 갈라서 멈춥니다.**

        전부 접어서 재시도하면 결정적인 실패가 5초마다 같은 요청을 영원히 되풀이합니다.
        갈래는 dispatch 와 같습니다 (`contracts.md`).
        """
        try:
            report = await self._drain_pages(position)
        except LiveAuthError as error:
            # 같은 토큰이라 dispatch 도 곧 같은 벽을 칩니다. 자격 증명이 고쳐졌다는
            # 신호는 재기동이고, 그때 lane 이 같이 되살아납니다.
            return await self._block_lane(position, LaneStatus.BLOCKED_AUTH, error)
        except LiveSnapshotStoppedError as error:
            return await self._block_lane(position, LaneStatus.STOPPED_NOT_FOUND, error)
        except LiveContractError as error:
            # **피드만 멈추면 안 됩니다.** 그 회의의 명제가 색인에 안 쌓이는데 cycle 은
            # 계속 돌아서, 낡은 색인으로 고른 shortlist 가 신선도 제외와 CREATE 중복을
            # 조용히 쌓습니다. 이 lane 을 되살리는 경로는 없습니다 — 배포로만 풀립니다.
            return await self._block_lane(position, LaneStatus.BLOCKED_CONTRACT, error)
        except Exception as error:  # noqa: BLE001 — 일시 실패는 다음 주기가 다시 받습니다
            self._record_isolated(position.note_id, error)
            return _failed_report(position, error)
        self._isolated.clear(str(position.note_id))
        return report

    async def _block_lane(
        self, position: FeedPosition, status: LaneStatus, error: Exception
    ) -> FeedNoteReport:
        error_type = type(error).__name__
        if status is LaneStatus.STOPPED_NOT_FOUND and await self._deleted.purge_if_deleted(
            position.note_id
        ):
            # server 가 지운 노트입니다. lane 을 세우면 방금 지운 행이 되살아나서 세우지 않습니다.
            logger.info(
                "지운 노트라 피드 lane 을 세우지 않고 다시 정리했습니다: lane_status=%s error_type=%s",
                status,
                error_type,
                extra={"note_id": str(position.note_id)},
            )
            self._isolated.clear(str(position.note_id))
            return _failed_report(position, error)
        # **접기를 안 탑니다.** 회의당 한 번이고, 그 뒤 그 회의는 `active()` 에서 빠집니다.
        # 404 인데 표식이 없으면 삭제 메시지가 아직 안 온 경합이라 경보가 아닙니다 (APP-711).
        logger.log(
            logging.WARNING if status is LaneStatus.STOPPED_NOT_FOUND else logging.ERROR,
            "명제 변경 피드가 실시간 lane 을 세웠습니다: lane_status=%s error_type=%s",
            status,
            error_type,
            extra={"note_id": str(position.note_id)},
        )
        await self._progress.block_lane(position.note_id, status, error_type)
        # 앞선 일시 실패가 남긴 억제 항목을 버립니다. 성공 경로의 pop 을 못 만나는 자리라
        # 안 지우면 그 항목이 프로세스 수명 동안 남습니다.
        self._isolated.clear(str(position.note_id))
        return _failed_report(position, error)

    async def _drain_pages(self, position: FeedPosition) -> FeedNoteReport:
        cursor = position.cursor
        drained = 0
        completed = False
        for _ in range(self._policy.max_pages):
            page = await self._feed.changes(
                position.note_id, since=cursor, limit=self._policy.page_limit
            )
            if not page.changes:
                # 빈 결과면 커서를 그대로 둡니다. 옮기면 못 받은 행이 생깁니다.
                completed = True
                break
            await self._index_page(position.note_id, page)
            previous, cursor = cursor, page.next_cursor
            drained += len(page.changes)
            if cursor is not None and not await self._progress.save_cursor(
                position.note_id, cursor, previous=previous
            ):
                # 다른 소비자가 받고 있거나, 읽는 사이 노트가 지워져 진행 행이 사라졌습니다.
                # 뒤 판이면 방금 쓴 색인을 여기서 지웁니다 (APP-711).
                await self._deleted.purge_if_deleted(position.note_id)
                return FeedNoteReport(position.note_id, drained, backfilled=position.cursor is None)
            if len(page.changes) < self._policy.page_limit:
                completed = True
                break
        fill = await self._index.fill_embeddings(position.note_id, self._policy.embedding_batch)
        # **여기까지 와야 동결합니다.** dispatch 가 전사를 끝냈고, 더 받을 행도 아직
        # 임베딩이 없는 행도 없을 때뿐입니다. 하나라도 남았는데 멈추면 마지막 변경
        # 이나 그 회의의 벡터 축이 영영 안 채워집니다.
        #
        # **채운 개수가 아니라 남은 행으로 봅니다.** provider 가 빈 응답을 정상으로
        # 돌려주면 0 을 채우고도 NULL 행이 남습니다.
        if position.processed_to_end and completed and not fill.pending:
            await self._progress.stop_feed(position.note_id)
        return FeedNoteReport(
            position.note_id,
            drained,
            fill.filled,
            fill.abandoned,
            drain_completed=completed,
            backfilled=position.cursor is None,
            embedding_pending=fill.pending,
        )

    async def _index_page(self, note_id: Tsid, page: ProposalChangePage) -> None:
        revisions = [revision for change in page.changes for revision in change.revisions]
        if revisions:
            await self._index.upsert_proposals(note_id, revisions)

    def _record_isolated(self, note_id: Tsid, error: Exception) -> None:
        note = str(note_id)
        self._isolated.record(note, error, note_id=note)


def _lock_key(note_id: Tsid) -> str:
    """dispatch 는 note id 그대로를 씁니다. 같은 키면 cycle 내내 피드가 굶습니다."""
    return f"proposal-feed:{note_id}"


def _failed_report(position: FeedPosition, error: Exception) -> FeedNoteReport:
    return FeedNoteReport(
        position.note_id,
        backfilled=position.cursor is None,
        error_type=type(error).__name__,
    )
