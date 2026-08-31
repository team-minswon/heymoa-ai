"""후보 operation 피드를 cycle 밖에서 소비합니다.

**dispatch tick 에 합류시키지 않습니다.** 피드 실패가 그 회의의 분류를 끊으면 안 되고,
8초 예산 안에 피드 왕복을 넣을 이유도 없습니다. 주기가 따로 돌면 실패도 따로 멈춥니다.
"""

import logging
from dataclasses import dataclass

from heymoa.application.dto.candidate_feed import CandidateOperationPage, FeedOperation
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.context_index import ContextIndex, EvidenceAddition
from heymoa.application.interfaces.live.feed import (
    CandidateOperationFeed,
    FeedPosition,
    LiveFeedCursors,
)

__all__ = ["CandidateFeedService", "FeedNoteReport", "FeedTickReport"]

logger = logging.getLogger(__name__)

PAGE_LIMIT = 100
"""한 번에 받는 행 수입니다. 계약 상한은 500 이고 기본이 이 값입니다."""

MAX_PAGES = 5
"""한 주기에 한 회의가 받는 페이지 수입니다.

**백필이 다른 회의를 굶기지 않게 자릅니다.** 못 끝낸 나머지는 커서가 남아 다음 주기가
이어 받습니다.
"""

EMBEDDING_BATCH = 64
"""한 주기에 한 회의가 채우는 임베딩 수입니다. 과금이라 몰아치지 않습니다."""


@dataclass(frozen=True, slots=True)
class FeedNoteReport:
    note_id: Tsid
    drained: int = 0
    embedded: int = 0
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


class CandidateFeedService:
    def __init__(
        self,
        feed: CandidateOperationFeed,
        cursors: LiveFeedCursors,
        index: ContextIndex,
        *,
        enabled: bool = True,
    ) -> None:
        self._feed = feed
        self._cursors = cursors
        self._index = index
        self._enabled = enabled
        self._repeated: dict[str, str] = {}

    async def tick(self) -> FeedTickReport:
        if not self._enabled:
            return FeedTickReport()
        try:
            positions = await self._cursors.active()
        except Exception as error:  # noqa: BLE001
            return FeedTickReport(discovery_error_type=type(error).__name__)
        reports = []
        for position in positions:
            reports.append(await self._drain_note(position))
        return FeedTickReport(tuple(reports))

    async def _drain_note(self, position: FeedPosition) -> FeedNoteReport:
        """회의 하나를 끝까지 봅니다. **실패는 여기서 멈춥니다.**"""
        backfilled = position.cursor is None
        try:
            report = await self._drain(position)
        except Exception as error:  # noqa: BLE001
            self._log_isolated(position.note_id, error)
            return FeedNoteReport(
                position.note_id,
                backfilled=backfilled,
                error_type=type(error).__name__,
            )
        self._repeated.pop(str(position.note_id), None)
        return report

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
                await self._cursors.save(position.note_id, cursor)
            if len(page.operations) < PAGE_LIMIT:
                completed = True
                break
        embedded = await self._index.fill_embeddings(position.note_id, EMBEDDING_BATCH)
        return FeedNoteReport(
            position.note_id,
            drained,
            embedded,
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
        logger.error(
            "후보 피드 소비를 격리했습니다: error_type=%s",
            error_type,
            extra={"note_id": note},
        )


def _added(operation: FeedOperation) -> EvidenceAddition | None:
    if operation.added_evidence_revision is None or not operation.added_evidence:
        return None
    return EvidenceAddition(
        operation.candidate_id,
        operation.added_evidence_revision,
        operation.added_evidence,
    )
