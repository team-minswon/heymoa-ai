"""프로젝트 지식 색인 따라잡기입니다. 색인 판 뒤로 바뀐 것만 읽어 덮어쓰고, 다 쓴 뒤에 판을 올립니다."""

from dataclasses import replace

import pytest

from heymoa.application.dto.meeting_analysis.input import MeetingProposalDto
from heymoa.application.dto.project_analysis.input import ApprovedItemDto, ApprovedReferenceDto
from heymoa.application.dto.project_knowledge import (
    KnowledgeChangesDto,
    KnowledgeChangesReadDto,
    KnowledgeReaderDto,
    KnowledgeReadError,
    KnowledgeReadFailure,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.knowledge.project_knowledge_index import (
    EligibleScoresDto,
    KnowledgeScoreDto,
    ScoreFloorDto,
)
from heymoa.application.services.project_analysis.project_index_sync_service import (
    ProjectIndexSyncService,
)
from tests.unit.application.knowledge_graph.graph_double import PROJECT, READER, item


class Changes:
    """변경분 쪽을 차례로 냅니다. 쪽이 예외면 그 읽기에서 실패합니다."""

    def __init__(self, *pages: KnowledgeChangesDto | KnowledgeReadError) -> None:
        self.pages = list(pages)
        self.reads: list[KnowledgeChangesReadDto] = []

    async def read_changes(
        self, reader: KnowledgeReaderDto, query: KnowledgeChangesReadDto
    ) -> KnowledgeChangesDto:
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
        self.applied: list[tuple[tuple[ApprovedItemDto, ...], tuple[Tsid, ...]]] = []
        self.advanced: list[int] = []

    async def find_version(self, project_id: Tsid) -> int | None:
        return self.version

    async def apply_changes(
        self,
        project_id: Tsid,
        approval_version: int,
        items: tuple[ApprovedItemDto, ...],
        ended: tuple[Tsid, ...],
    ) -> bool:
        if approval_version < self.fence:
            return False
        self.fence = approval_version
        self.applied.append((items, ended))
        return True

    async def advance_version(self, project_id: Tsid, approval_version: int) -> None:
        self.advanced.append(approval_version)

    async def find_all_by_references(
        self, project_id: Tsid, references: tuple[ApprovedReferenceDto, ...]
    ) -> tuple[ApprovedItemDto, ...]:
        raise AssertionError("따라잡기는 항목을 읽지 않습니다")

    async def find_scores(
        self, project_id: Tsid, queries: tuple[str, ...]
    ) -> tuple[tuple[KnowledgeScoreDto, ...], ...]:
        raise AssertionError("따라잡기는 재지 않습니다")

    async def find_eligible_scores(
        self, project_id: Tsid, proposals: tuple[MeetingProposalDto, ...], floor: ScoreFloorDto
    ) -> EligibleScoresDto:
        raise AssertionError("따라잡기는 재지 않습니다")


def page(version: int, *items: ApprovedItemDto, cursor: str | None = None) -> KnowledgeChangesDto:
    return KnowledgeChangesDto(version, items, (Tsid(9),), cursor)


async def test_색인이_요청_승인_버전까지_와_있으면_서버를_읽지_않습니다() -> None:
    changes, index = Changes(), Index(version=5)
    await ProjectIndexSyncService(changes, index, 3).catch_up(READER, PROJECT, 3)
    assert (changes.reads, index.advanced) == ([], [])


async def test_한_번도_따라잡지_않은_색인은_처음부터_읽습니다() -> None:
    changes, index = Changes(page(6)), Index(version=None)
    await ProjectIndexSyncService(changes, index, 3).catch_up(READER, PROJECT, 6)
    assert [read.since for read in changes.reads] == [0]


async def test_색인_판_뒤로_바뀐_항목을_덮어쓰고_끝난_항목을_지운_뒤_응답_판을_기록합니다() -> None:
    changes, index = Changes(page(6, item(1))), Index(version=3)
    await ProjectIndexSyncService(changes, index, 3).catch_up(READER, PROJECT, 6)
    assert (
        [(read.since, read.cursor) for read in changes.reads],
        index.applied,
        index.advanced,
    ) == ([(3, None)], [((item(1),), (Tsid(9),))], [6])


async def test_이어_읽을_자리가_있으면_같은_판부터_이어_읽고_마지막_쪽의_판을_기록합니다() -> None:
    changes = Changes(page(6, item(1), cursor="c-2"), page(6, item(2)))
    index = Index(version=3)
    await ProjectIndexSyncService(changes, index, 3).catch_up(READER, PROJECT, 6)
    assert (
        [(read.since, read.cursor) for read in changes.reads],
        len(index.applied),
        index.advanced,
    ) == ([(3, None), (3, "c-2")], 2, [6])


async def test_이어_읽는_사이_승인_버전이_오르면_같은_판부터_처음부터_다시_읽습니다() -> None:
    conflict = KnowledgeReadError(KnowledgeReadFailure.CONFLICT)
    changes = Changes(page(6, item(1), cursor="c-2"), conflict, page(7, item(1), item(2)))
    index = Index(version=3)
    await ProjectIndexSyncService(changes, index, 3).catch_up(READER, PROJECT, 6)
    assert (
        [(read.since, read.cursor) for read in changes.reads],
        index.advanced,
    ) == ([(3, None), (3, "c-2"), (3, None)], [7])


async def test_충돌이_계속되면_판을_올리지_않고_일시_실패로_끝냅니다() -> None:
    conflict = KnowledgeReadError(KnowledgeReadFailure.CONFLICT)
    changes = Changes(*(conflict for _ in range(3)))
    index = Index(version=3)
    with pytest.raises(KnowledgeReadError) as raised:
        await ProjectIndexSyncService(changes, index, 3).catch_up(READER, PROJECT, 6)
    assert (raised.value.code, len(changes.reads), index.advanced) == (
        KnowledgeReadFailure.UNAVAILABLE,
        3,
        [],
    )


async def test_이어_읽다_실패하면_판을_올리지_않고_실패를_올립니다() -> None:
    failure = KnowledgeReadError(KnowledgeReadFailure.UNAVAILABLE)
    changes = Changes(page(6, item(1), cursor="c-2"), failure)
    index = Index(version=3)
    with pytest.raises(KnowledgeReadError):
        await ProjectIndexSyncService(changes, index, 3).catch_up(READER, PROJECT, 6)
    assert index.advanced == []


def test_바뀐_항목과_끝난_항목이_겹치는_변경분은_만들어지지_않습니다() -> None:
    with pytest.raises(ValueError):
        KnowledgeChangesDto(6, (item(1),), (item(1).reference.id,), None)


def test_과거_항목이_섞인_변경분은_만들어지지_않습니다() -> None:
    with pytest.raises(ValueError):
        KnowledgeChangesDto(6, (replace(item(1), current=False),), (), None)


async def test_더_새_판이_쓰기_시작했으면_남은_쪽을_읽지_않고_판을_올리지_않습니다() -> None:
    changes = Changes(page(6, item(1), cursor="c-2"), page(6, item(2)))
    index = Index(version=3, fence=7)
    await ProjectIndexSyncService(changes, index, 3).catch_up(READER, PROJECT, 6)
    assert (len(changes.reads), index.applied, index.advanced) == (1, [], [])


async def test_충돌을_다시_읽는_횟수는_정책_값을_따릅니다() -> None:
    conflict = KnowledgeReadError(KnowledgeReadFailure.CONFLICT)
    changes = Changes(conflict, conflict, page(6))
    with pytest.raises(KnowledgeReadError):
        await ProjectIndexSyncService(changes, Index(version=3), 2).catch_up(READER, PROJECT, 6)
    assert len(changes.reads) == 2
