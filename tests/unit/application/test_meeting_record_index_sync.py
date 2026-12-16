"""회의록 항목 색인 따라잡기 (APP-1462). 색인 판 뒤로 승인된 것만 읽어 쓰고, 다 쓴 뒤에 판을 올립니다."""

import pytest

from heymoa.application.dto.meeting_record import (
    MeetingRecordChangesDto,
    MeetingRecordChangesReadDto,
    MeetingRecordItemDto,
    MeetingRecordScoreDto,
)
from heymoa.application.dto.project_knowledge import (
    KnowledgeReaderDto,
    KnowledgeReadError,
    KnowledgeReadFailure,
)
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.services.meeting_record_index_sync_service import (
    MeetingRecordIndexSyncService,
)

PROJECT = parse_tsid("0HZX2K7M9Q4AE")
NOTE = parse_tsid("0HZX2K7M9Q4AB")
READER = KnowledgeReaderDto(parse_tsid("0HZX2K7M9Q4AD"), parse_tsid("0HZX2K7M9Q4AC"))


def _item(number: int) -> MeetingRecordItemDto:
    return MeetingRecordItemDto(NOTE, Tsid(100 + number), 1, f"항목 {number}")


class Changes:
    """변경분 쪽을 차례로 냅니다. 쪽이 예외면 그 읽기에서 실패합니다."""

    def __init__(self, *pages: MeetingRecordChangesDto | KnowledgeReadError) -> None:
        self.pages = list(pages)
        self.reads: list[MeetingRecordChangesReadDto] = []

    async def read_changes(
        self, reader: KnowledgeReaderDto, query: MeetingRecordChangesReadDto
    ) -> MeetingRecordChangesDto:
        self.reads.append(query)
        page = self.pages.pop(0)
        if isinstance(page, KnowledgeReadError):
            raise page
        return page


class Index:
    def __init__(self, version: int | None, fence: int = 0) -> None:
        self.version = version
        self.fence = fence
        """다른 따라잡기가 쓰기 시작한 가장 새 판입니다. 이보다 옛 판의 쪽은 쓰지 않습니다."""
        self.applied: list[tuple[MeetingRecordItemDto, ...]] = []
        self.advanced: list[int] = []

    async def find_version(self, project_id: Tsid) -> int | None:
        return self.version

    async def apply_changes(
        self, project_id: Tsid, approval_version: int, items: tuple[MeetingRecordItemDto, ...]
    ) -> bool:
        if approval_version < self.fence:
            return False
        self.fence = approval_version
        self.applied.append(items)
        return True

    async def advance_version(self, project_id: Tsid, approval_version: int) -> None:
        self.advanced.append(approval_version)

    async def find_scores(self, note_ids: object, query: str) -> tuple[MeetingRecordScoreDto, ...]:
        raise AssertionError("따라잡기는 재지 않습니다")


def _sync(changes: Changes, index: Index) -> MeetingRecordIndexSyncService:
    return MeetingRecordIndexSyncService(changes, index, 3)


async def test_이미_그_판이면_서버를_읽지_않습니다() -> None:
    changes, index = Changes(), Index(5)
    await _sync(changes, index).catch_up(READER, PROJECT, 5)
    assert (changes.reads, index.advanced) == ([], [])


async def test_색인_판부터_쪽을_끝까지_읽어_쓰고_마지막_쪽의_판으로_올립니다() -> None:
    changes = Changes(
        MeetingRecordChangesDto(6, (_item(1),), "c-2"),
        MeetingRecordChangesDto(6, (_item(2),), None),
    )
    index = Index(3)
    await _sync(changes, index).catch_up(READER, PROJECT, 6)
    assert (
        [(read.since, read.cursor) for read in changes.reads],
        index.applied,
        index.advanced,
    ) == ([(3, None), (3, "c-2")], [(_item(1),), (_item(2),)], [6])


async def test_한_번도_따라잡지_않았으면_처음부터_읽습니다() -> None:
    changes = Changes(MeetingRecordChangesDto(2, (), None))
    await _sync(changes, Index(None)).catch_up(READER, PROJECT, 2)
    assert changes.reads[0].since == 0


async def test_판_충돌이면_같은_since_로_처음부터_다시_읽습니다() -> None:
    changes = Changes(
        MeetingRecordChangesDto(6, (_item(1),), "c-2"),
        KnowledgeReadError(KnowledgeReadFailure.CONFLICT),
        MeetingRecordChangesDto(7, (_item(1), _item(2)), None),
    )
    index = Index(3)
    await _sync(changes, index).catch_up(READER, PROJECT, 7)
    assert ([(read.since, read.cursor) for read in changes.reads], index.advanced) == (
        [(3, None), (3, "c-2"), (3, None)],
        [7],
    )


async def test_충돌이_상한만큼_이어지면_판을_올리지_않고_UNAVAILABLE_입니다() -> None:
    conflict = KnowledgeReadError(KnowledgeReadFailure.CONFLICT)
    index = Index(3)
    with pytest.raises(KnowledgeReadError, match="UNAVAILABLE"):
        await _sync(Changes(conflict, conflict, conflict), index).catch_up(READER, PROJECT, 7)
    assert index.advanced == []


async def test_충돌이_아닌_실패는_그대로_올립니다() -> None:
    with pytest.raises(KnowledgeReadError, match="ACCESS_DENIED"):
        await _sync(
            Changes(KnowledgeReadError(KnowledgeReadFailure.ACCESS_DENIED)), Index(3)
        ).catch_up(READER, PROJECT, 7)


async def test_더_새_판의_따라잡기가_쓰는_중이면_판을_올리지_않습니다() -> None:
    index = Index(3, fence=9)
    await _sync(Changes(MeetingRecordChangesDto(7, (_item(1),), None)), index).catch_up(
        READER, PROJECT, 7
    )
    assert (index.applied, index.advanced) == ([], [])
