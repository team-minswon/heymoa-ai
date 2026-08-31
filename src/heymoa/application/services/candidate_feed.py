"""후보 operation 피드를 cycle 밖에서 소비합니다.

**dispatch tick 에 합류시키지 않습니다.** 피드 실패가 그 회의의 분류를 끊으면 안 되고,
8초 예산 안에 피드 왕복을 넣을 이유도 없습니다. 주기가 따로 돌면 실패도 따로 멈춥니다.
"""

import logging
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass

from heymoa.application.dto.candidate_feed import CandidateOperationPage, FeedOperation
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.context_index import ContextIndex, EvidenceAddition
from heymoa.application.interfaces.live.errors import (
    LiveAuthError,
    LiveContractError,
    LiveSnapshotStoppedError,
)
from heymoa.application.interfaces.live.feed import (
    CandidateOperationFeed,
    FeedPosition,
    LiveFeedProgress,
)
from heymoa.domain.value_objects.live_dispatch import LaneStatus

__all__ = ["CandidateFeedService", "FeedNoteReport", "FeedTickReport"]

logger = logging.getLogger(__name__)

PAGE_LIMIT = 100
"""한 번에 받는 행 수입니다. 계약 상한은 500 이고 기본이 이 값입니다."""

MAX_PAGES = 5
"""한 주기에 한 회의가 받는 페이지 수입니다.

**백필이 다른 회의를 굶기지 않게 자릅니다.** 못 끝낸 나머지는 커서가 남아 다음 주기가
이어 받습니다.
"""

MAX_SUPPRESSED = 256
"""로그 접기 상태를 담아 둘 회의 수입니다.

**상한이 없으면 회의 수에 비례해 늡니다.** worker 하나가 회의 전부를 처리하고 원장은
영구 보존이라, 지나간 회의의 항목이 프로세스 수명 동안 남습니다 (`VectorCache.MAX_ENTRIES`
와 같은 이유입니다). 넘으면 오래 넣은 것부터 버립니다 — 밀려난 회의는 다음 실패를 한 번
더 낼 뿐입니다.
"""

EMBEDDING_BATCH = 64
"""한 주기에 한 회의가 채우는 임베딩 수입니다. 과금이라 몰아치지 않습니다."""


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


@dataclass(frozen=True, slots=True)
class FeedTickReport:
    notes: tuple[FeedNoteReport, ...] = ()
    discovery_error_type: str | None = None
    """활성 회의 목록을 못 읽은 자리입니다. 없으면 DB 장애가 정상 주기로 집계됩니다."""
    elapsed_ms: int = 0
    """주기 하나가 쓴 시간입니다.

    **건수만으로는 느려진 것을 못 봅니다.** 회의를 차례로 도는 자리라 왕복 하나가 길어지면
    나머지가 통째로 밀리는데, 소비한 행 수는 그대로입니다.
    """


class CandidateFeedService:
    def __init__(
        self,
        feed: CandidateOperationFeed,
        progress: LiveFeedProgress,
        index: ContextIndex,
        *,
        enabled: bool = True,
        max_suppressed: int = MAX_SUPPRESSED,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._feed = feed
        self._progress = progress
        self._index = index
        self._enabled = enabled
        self._repeated: OrderedDict[str, str] = OrderedDict()
        self._max_suppressed = max_suppressed
        self._monotonic = monotonic

    async def tick(self) -> FeedTickReport:
        if not self._enabled:
            return FeedTickReport()
        started = self._monotonic()
        try:
            positions = await self._progress.active()
        except Exception as error:  # noqa: BLE001
            return FeedTickReport(
                discovery_error_type=type(error).__name__, elapsed_ms=self._elapsed(started)
            )
        reports = []
        for position in positions:
            reports.append(await self._isolated(position))
        return FeedTickReport(tuple(reports), elapsed_ms=self._elapsed(started))

    def _elapsed(self, started: float) -> int:
        return max(0, round((self._monotonic() - started) * 1000))

    async def _isolated(self, position: FeedPosition) -> FeedNoteReport:
        """회의 하나의 실패가 뒤 회의로 안 번지게 합니다.

        **오류 처리 자체가 실패하는 자리가 있습니다.** `_drain_note` 안에서 lane 을
        세우거나 피드를 멈추다가 원장이 죽으면 그것이 tick 까지 빠져나가 뒤 회의들이
        통째로 굶습니다.
        """
        try:
            return await self._drain_note(position)
        except Exception as error:  # noqa: BLE001
            self._log_isolated(position.note_id, error)
            return _failed(position, error)

    async def _drain_note(self, position: FeedPosition) -> FeedNoteReport:
        """회의 하나를 끝까지 봅니다. **실패는 여기서 갈라서 멈춥니다.**

        전부 접어서 재시도하면 결정적인 실패가 5초마다 같은 요청을 영원히 되풀이합니다.
        갈래는 dispatch 와 같습니다 (`contracts.md`).
        """
        try:
            report = await self._drain(position)
        except LiveAuthError as error:
            # 같은 토큰이라 dispatch 도 곧 같은 벽을 칩니다. 자격 증명이 고쳐졌다는
            # 신호는 재기동이고, 그때 lane 이 같이 되살아납니다.
            return await self._blocked(position, LaneStatus.BLOCKED_AUTH, error)
        except LiveSnapshotStoppedError as error:
            return await self._blocked(position, LaneStatus.STOPPED_NOT_FOUND, error)
        except LiveContractError as error:
            # **피드만 멈추면 안 됩니다.** 그 회의의 후보가 색인에 안 쌓이는데 cycle 은
            # 계속 돌아서, 낡은 색인으로 고른 shortlist 가 신선도 제외와 CREATE 중복을
            # 조용히 쌓습니다. dispatch 와 같은 전이라 resume 경로도 공유합니다.
            return await self._blocked(position, LaneStatus.BLOCKED_CONTRACT, error)
        except Exception as error:  # noqa: BLE001 — 일시 실패는 다음 주기가 다시 받습니다
            self._log_isolated(position.note_id, error)
            return _failed(position, error)
        self._repeated.pop(str(position.note_id), None)
        return report

    async def _blocked(
        self, position: FeedPosition, status: LaneStatus, error: Exception
    ) -> FeedNoteReport:
        self._log_isolated(position.note_id, error)
        await self._progress.block_lane(position.note_id, status, type(error).__name__)
        # **종결 전이에서도 접기 상태를 버립니다.** 성공 경로의 pop 을 못 만나는 자리라,
        # 안 지우면 그 항목이 프로세스 수명 동안 남습니다. lane 이 되살아나 같은 실패를
        # 다시 내면 그때는 로그가 나야 합니다.
        self._repeated.pop(str(position.note_id), None)
        return _failed(position, error)

    async def _drain(self, position: FeedPosition) -> FeedNoteReport:
        cursor = position.cursor
        drained = 0
        completed = False
        for _ in range(MAX_PAGES):
            page = await self._feed.operations(position.note_id, since=cursor, limit=PAGE_LIMIT)
            if not page.operations:
                # 빈 결과면 커서를 그대로 둡니다. 옮기면 못 받은 행이 생깁니다.
                completed = True
                break
            await self._apply(position.note_id, page)
            cursor = page.next_cursor
            drained += len(page.operations)
            if cursor is not None:
                await self._progress.save(position.note_id, cursor)
            if len(page.operations) < PAGE_LIMIT:
                completed = True
                break
        fill = await self._index.fill_embeddings(position.note_id, EMBEDDING_BATCH)
        # **여기까지 와야 동결합니다.** dispatch 가 전사를 끝냈고, 더 받을 행도 아직
        # 임베딩이 없는 행도 없을 때뿐입니다. 하나라도 남았는데 멈추면 마지막 operation
        # 이나 그 회의의 벡터 축이 영영 안 채워집니다.
        #
        # **채운 개수가 아니라 남은 행으로 봅니다.** provider 가 빈 응답을 정상으로
        # 돌려주면 0 을 채우고도 NULL 행이 남습니다.
        if position.processed_to_end and completed and not fill.pending:
            await self._progress.stop(position.note_id)
        return FeedNoteReport(
            position.note_id,
            drained,
            fill.filled,
            fill.abandoned,
            drain_completed=completed,
            backfilled=position.cursor is None,
        )

    async def _apply(self, note_id: Tsid, page: CandidateOperationPage) -> None:
        revisions = [revision for operation in page.operations for revision in operation.revisions]
        if revisions:
            await self._index.upsert_candidates(note_id, revisions)
        additions = [addition for operation in page.operations if (addition := _added(operation))]
        if additions:
            await self._index.add_evidence(note_id, additions)

    def _log_isolated(self, note_id: Tsid, error: Exception) -> None:
        """처음과 유형이 바뀔 때만 냅니다. 개수는 주기 보고가 들고 있습니다."""
        error_type = type(error).__name__
        note = str(note_id)
        if self._repeated.get(note) == error_type:
            return
        self._repeated[note] = error_type
        while len(self._repeated) > self._max_suppressed:
            self._repeated.popitem(last=False)
        logger.error(
            "후보 피드 소비를 격리했습니다: error_type=%s",
            error_type,
            extra={"note_id": note},
        )


def _failed(position: FeedPosition, error: Exception) -> FeedNoteReport:
    return FeedNoteReport(
        position.note_id,
        backfilled=position.cursor is None,
        error_type=type(error).__name__,
    )


def _added(operation: FeedOperation) -> EvidenceAddition | None:
    if operation.added_evidence_revision is None or not operation.added_evidence:
        return None
    return EvidenceAddition(
        operation.candidate_id,
        operation.added_evidence_revision,
        operation.added_evidence,
    )
