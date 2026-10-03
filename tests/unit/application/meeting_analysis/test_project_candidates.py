import asyncio
from collections.abc import Callable
from dataclasses import replace
from typing import Literal

import pytest
from tests.unit.application.knowledge_graph.graph_double import (
    PROJECT,
    READER,
    VERSION,
    FakeKnowledgeGraph,
    item,
    policy,
    relation,
)

from heymoa.application.dto.knowledge_summary import KnowledgeSummaryDto
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto, MeetingProposalDto
from heymoa.application.dto.meeting_analysis.report import TargetCollectionReportDto
from heymoa.application.dto.project_analysis.input import ApprovedItemDto, ApprovedReferenceDto
from heymoa.application.dto.project_knowledge import (
    KnowledgeEntriesDto,
    KnowledgeItemDto,
    KnowledgeItemReadDto,
    KnowledgeItemsDto,
    KnowledgeItemsReadDto,
    KnowledgeReaderDto,
    KnowledgeReadError,
    KnowledgeReadFailure,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.project_knowledge_index import (
    EligibleScoresDto,
    KnowledgeScoreDto,
    ScoreFloorDto,
)
from heymoa.application.policies.meeting_analysis import ProjectCandidatePolicy
from heymoa.application.services.chat.search.graph_retriever import GraphRetriever
from heymoa.application.services.project_analysis.project_candidate_service import (
    ProjectCandidateService,
)
from heymoa.application.services.project_analysis.project_index_sync_service import (
    ProjectIndexSyncService,
)


class _Knowledge:
    """서버의 현재 승인 버전으로 페이지 목록을 차례로 냅니다. 마지막 페이지만 `more` 가 거짓입니다."""

    def __init__(
        self,
        pages: list[tuple[ApprovedItemDto, ...]],
        *,
        version: int = VERSION,
        conflict_at: int | None = None,
    ) -> None:
        self.pages = pages
        self.version = version
        self.conflict_at = conflict_at
        """이 순번의 읽기에서 다른 확정이 승인 버전을 올려 서버가 CONFLICT 로 답합니다."""
        self.reads: list[KnowledgeItemsReadDto] = []

    async def read_items(
        self, reader: KnowledgeReaderDto, query: KnowledgeItemsReadDto
    ) -> KnowledgeItemsDto:
        self.reads.append(query)
        index = len(self.reads) - 1
        if index == self.conflict_at:
            raise KnowledgeReadError(KnowledgeReadFailure.CONFLICT)
        page = index % len(self.pages)
        items = self.pages[page]
        more = page + 1 < len(self.pages)
        return KnowledgeItemsDto(
            self.version, KnowledgeEntriesDto(items, more, items[-1].reference.id if more else None)
        )

    async def read_item(
        self, reader: KnowledgeReaderDto, query: KnowledgeItemReadDto
    ) -> KnowledgeItemDto:
        raise AssertionError("따라잡기는 항목 상세를 읽지 않습니다")

    async def read_summary(
        self, reader: KnowledgeReaderDto, project_id: Tsid, approval_version: int | None = None
    ) -> KnowledgeSummaryDto:
        raise AssertionError("따라잡기는 요약을 읽지 않습니다")


class _Index:
    def __init__(
        self,
        version: int | None = None,
        axes: tuple[KnowledgeScoreDto, ...] = (),
        items: tuple[ApprovedItemDto, ...] = (),
        moves: tuple[int | None, ...] = (),
    ) -> None:
        self.version = version
        self.axes = axes
        self.items = items
        self.moves = list(moves)
        """재는 동안 다른 교체가 색인을 차례로 이 승인 버전으로 옮깁니다. None 은 교체 중입니다."""
        self.replaced: list[tuple[int, tuple[ApprovedItemDto, ...]]] = []
        self.queries: list[tuple[str, ...]] = []

    async def find_version(self, project_id: Tsid) -> int | None:
        return self.version

    async def replace_all(
        self, project_id: Tsid, approval_version: int, items: tuple[ApprovedItemDto, ...]
    ) -> None:
        self.replaced.append((approval_version, items))
        self.version = approval_version

    async def find_all_by_references(
        self, project_id: Tsid, references: tuple[ApprovedReferenceDto, ...]
    ) -> tuple[ApprovedItemDto, ...]:
        return tuple(entry for entry in self.items if entry.reference in references)

    async def find_scores(
        self, project_id: Tsid, queries: tuple[str, ...]
    ) -> tuple[tuple[KnowledgeScoreDto, ...], ...]:
        raise AssertionError("프로젝트 대비는 문턱을 넘은 축만 잽니다")

    async def find_eligible_scores(
        self, project_id: Tsid, proposals: tuple[MeetingProposalDto, ...], floor: ScoreFloorDto
    ) -> EligibleScoresDto:
        queries = tuple(proposal.content for proposal in proposals)
        self.queries.append(queries)
        if self.moves:
            self.version = self.moves.pop(0)
        passed = tuple(
            axes
            for axes in self.axes
            if axes.surface >= floor.surface
            or (axes.semantic is not None and axes.semantic >= floor.semantic)
        )
        return EligibleScoresDto(tuple(passed for _ in queries), len(queries) * len(self.axes))


class _Observer:
    def __init__(self) -> None:
        self.reports: list[TargetCollectionReportDto] = []

    def report_collection(self, report: TargetCollectionReportDto) -> None:
        self.reports.append(report)


def _candidates(
    index: _Index,
    graph: FakeKnowledgeGraph,
    knowledge: _Knowledge | None = None,
    observer: _Observer | None = None,
    monotonic: Callable[[], float] = lambda: 0.0,
    **overrides: int | float,
) -> ProjectCandidateService:
    values: dict[str, int | float] = {
        "max_candidates": 5,
        "trigram_threshold": 0.05,
        "semantic_threshold": 0.0,
        "expansion_depth": 1,
        "max_recollections": 2,
        "index_embedding_batch": 8,
    }
    return ProjectCandidateService(
        ProjectIndexSyncService(knowledge or _Knowledge([()]), index),
        index,
        GraphRetriever(graph, policy()),
        ProjectCandidatePolicy.model_validate({**values, **overrides}),
        observer or _Observer(),
        monotonic=monotonic,
    )


def _pinned(meeting: MeetingInputDto) -> MeetingInputDto:
    return replace(meeting, project_id=PROJECT, approval_version=VERSION)


async def test_색인_승인_버전이_요청과_같으면_서버를_읽지_않습니다() -> None:
    knowledge, index = _Knowledge([(item(1),)]), _Index(version=3)
    version = await ProjectIndexSyncService(knowledge, index).catch_up(READER, PROJECT, 3)
    assert (version, knowledge.reads, index.replaced) == (3, [], [])


async def test_승인_버전이_다르면_첫_페이지를_버전_없이_읽고_응답_버전으로_이어_읽습니다() -> None:
    stale = replace(item(3), current=False)
    knowledge = _Knowledge([(item(1), stale), (item(2, revision=4),)], version=5)
    index = _Index(version=2)
    version = await ProjectIndexSyncService(knowledge, index).catch_up(READER, PROJECT, 3)
    assert (
        version,
        [(read.approval_version, read.page.after) for read in knowledge.reads],
        index.replaced,
    ) == (5, [(None, None), (5, stale.reference.id)], [(5, (item(1), item(2, revision=4)))])


async def test_서버의_현재_버전이_이미_색인과_같으면_색인을_바꾸지_않습니다() -> None:
    knowledge, index = _Knowledge([(item(1),)], version=5), _Index(version=5)
    version = await ProjectIndexSyncService(knowledge, index).catch_up(READER, PROJECT, 3)
    assert (version, len(knowledge.reads), index.replaced) == (5, 1, [])


async def test_이어_읽는_도중_승인_버전이_바뀌면_색인을_바꾸지_않고_충돌을_전파합니다() -> None:
    knowledge = _Knowledge([(item(1),), (item(2),)], version=5, conflict_at=1)
    index = _Index(version=2)
    with pytest.raises(KnowledgeReadError) as raised:
        await ProjectIndexSyncService(knowledge, index).catch_up(READER, PROJECT, 3)
    assert (raised.value.code, index.replaced) == (KnowledgeReadFailure.CONFLICT, [])


async def test_철회한_명제는_후보_질의에_싣지_않습니다(meeting: MeetingInputDto) -> None:
    index = _Index(version=VERSION)
    await _candidates(index, FakeKnowledgeGraph((), ())).collect_targets(READER, _pinned(meeting))
    assert "로컬 캐시를 사용합니다." not in index.queries[0]


async def test_두_축_순위를_합쳐_상위_후보만_고릅니다(meeting: MeetingInputDto) -> None:
    first, second, third = item(1), item(2), item(3)
    axes = (
        KnowledgeScoreDto(first.reference, 0.1, None),
        KnowledgeScoreDto(second.reference, 0.5, 0.9),
        KnowledgeScoreDto(third.reference, 0.9, 0.8),
    )
    index = _Index(version=VERSION, axes=axes, items=(first, second, third))
    graph = FakeKnowledgeGraph((first, second, third), ())
    collected = await _candidates(index, graph, max_candidates=2).collect_targets(
        READER, _pinned(meeting)
    )
    assert collected.sources[0].candidates == (second.reference, third.reference)


async def test_어느_축으로도_문턱을_넘지_못한_항목은_후보에_오르지_않습니다(
    meeting: MeetingInputDto,
) -> None:
    faint, close = item(1), item(2)
    axes = (
        KnowledgeScoreDto(faint.reference, 0.05, 0.1),
        KnowledgeScoreDto(close.reference, 0.4, None),
    )
    index = _Index(version=VERSION, axes=axes, items=(faint, close))
    graph = FakeKnowledgeGraph((faint, close), ())
    collected = await _candidates(
        index, graph, trigram_threshold=0.2, semantic_threshold=0.3
    ).collect_targets(READER, _pinned(meeting))
    assert collected.sources[0].candidates == (close.reference,)


async def test_표면_문턱에_못_미쳐도_의미_문턱을_넘으면_후보에_오릅니다(
    meeting: MeetingInputDto,
) -> None:
    """두 문턱이 갈리는 값이라 표면·의미 문턱을 뒤바꿔 넘기면 이 항목이 빠집니다."""
    meaning = item(1)
    index = _Index(
        version=VERSION, axes=(KnowledgeScoreDto(meaning.reference, 0.1, 0.3),), items=(meaning,)
    )
    graph = FakeKnowledgeGraph((meaning,), ())
    collected = await _candidates(
        index, graph, trigram_threshold=0.5, semantic_threshold=0.2
    ).collect_targets(READER, _pinned(meeting))
    assert collected.sources[0].candidates == (meaning.reference,)


async def test_현재_명제가_없으면_색인도_서버도_읽지_않습니다(meeting: MeetingInputDto) -> None:
    index = _Index()
    collected = await _candidates(index, FakeKnowledgeGraph((), ())).collect_targets(
        READER, replace(meeting, proposals=())
    )
    assert (collected.targets, index.queries, index.replaced) == ((), [], [])


async def test_후보에서_저장된_관계를_따라_현재_이웃만_더합니다(meeting: MeetingInputDto) -> None:
    candidate, neighbor, stale = item(1), item(2), replace(item(3), current=False)
    graph = FakeKnowledgeGraph(
        (candidate, neighbor, stale),
        (relation(10, candidate, neighbor), relation(11, stale, candidate)),
    )
    index = _Index(
        version=VERSION,
        axes=(KnowledgeScoreDto(candidate.reference, 0.9, None),),
        items=(candidate,),
    )
    collected = await _candidates(index, graph).collect_targets(READER, _pinned(meeting))
    assert (
        [target.reference for target in collected.targets],
        [stored.id for stored in collected.relations],
    ) == ([candidate.reference, neighbor.reference], [Tsid(10)])


async def test_모으는_도중_승인_버전이_오르면_서버의_현재_버전으로_다시_모읍니다(
    meeting: MeetingInputDto,
) -> None:
    candidate = item(1)
    graph = FakeKnowledgeGraph((candidate,), (), approval_version=VERSION + 1)
    knowledge = _Knowledge([(candidate,)], version=VERSION + 1)
    index = _Index(
        version=VERSION,
        axes=(KnowledgeScoreDto(candidate.reference, 0.9, None),),
        items=(candidate,),
    )
    collected = await _candidates(index, graph, knowledge).collect_targets(READER, _pinned(meeting))
    assert (
        [query.approval_version for query in graph.queries],
        [target.reference for target in collected.targets],
    ) == ([VERSION, VERSION + 1], [candidate.reference])


async def test_다시_모으는_상한을_넘어도_버전이_바뀌면_충돌을_전파합니다(
    meeting: MeetingInputDto,
) -> None:
    candidate = item(1)
    graph = FakeKnowledgeGraph((candidate,), (), approval_version=VERSION + 2)
    knowledge = _Knowledge([(candidate,)], version=VERSION + 1)
    index = _Index(
        version=VERSION,
        axes=(KnowledgeScoreDto(candidate.reference, 0.9, None),),
        items=(candidate,),
    )
    with pytest.raises(KnowledgeReadError) as raised:
        await _candidates(index, graph, knowledge, max_recollections=1).collect_targets(
            READER, _pinned(meeting)
        )
    assert (raised.value.code, len(graph.queries)) == (KnowledgeReadFailure.CONFLICT, 2)


async def test_충돌이_아닌_거절은_다시_모으지_않고_바로_전파합니다(
    meeting: MeetingInputDto,
) -> None:
    """대역 그래프는 다른 프로젝트를 읽으면 권한 거절로 답합니다."""
    candidate = item(1)
    graph = FakeKnowledgeGraph((candidate,), ())
    index = _Index(
        version=VERSION,
        axes=(KnowledgeScoreDto(candidate.reference, 0.9, None),),
        items=(candidate,),
    )
    with pytest.raises(KnowledgeReadError) as raised:
        await _candidates(index, graph).collect_targets(
            READER, replace(meeting, project_id=Tsid(999), approval_version=VERSION)
        )
    assert (raised.value.code, len(graph.queries)) == (KnowledgeReadFailure.ACCESS_DENIED, 1)


async def test_재는_사이_색인이_그_승인_버전에서_옮겨지면_목록부터_다시_읽어_모읍니다(
    meeting: MeetingInputDto,
) -> None:
    """후보가 비어 서버를 안 읽어도, 교체 중인 색인을 잰 결과를 그대로 쓰지 않습니다."""
    index = _Index(version=VERSION, moves=(None,))
    knowledge = _Knowledge([(item(1),)], version=VERSION + 1)
    await _candidates(index, FakeKnowledgeGraph((), ()), knowledge).collect_targets(
        READER, _pinned(meeting)
    )
    assert ([version for version, _ in index.replaced], len(index.queries)) == ([VERSION + 1], 2)


async def test_재는_사이_색인이_계속_옮겨지면_상한_뒤_충돌을_전파합니다(
    meeting: MeetingInputDto,
) -> None:
    index = _Index(version=VERSION, moves=(None, None, None))
    knowledge = _Knowledge([(item(1),)], version=VERSION)
    with pytest.raises(KnowledgeReadError) as raised:
        await _candidates(
            index, FakeKnowledgeGraph((), ()), knowledge, max_recollections=1
        ).collect_targets(READER, _pinned(meeting))
    assert (raised.value.code, len(index.queries)) == (KnowledgeReadFailure.CONFLICT, 2)


async def test_목록을_이어_읽는_도중_버전이_오르면_목록부터_다시_읽어_모읍니다(
    meeting: MeetingInputDto,
) -> None:
    candidate = item(1)
    graph = FakeKnowledgeGraph((candidate,), (), approval_version=VERSION + 1)
    knowledge = _Knowledge([(candidate,), (item(2),)], version=VERSION + 1, conflict_at=1)
    index = _Index(
        version=VERSION - 1,
        axes=(KnowledgeScoreDto(candidate.reference, 0.9, None),),
        items=(candidate,),
    )
    await _candidates(index, graph, knowledge).collect_targets(READER, _pinned(meeting))
    assert [version for version, _ in index.replaced] == [VERSION + 1]


async def test_다시_모은_횟수와_문턱_후보_도착_수를_보고합니다(meeting: MeetingInputDto) -> None:
    candidate, faint = item(1), item(2)
    graph = FakeKnowledgeGraph((candidate,), (), approval_version=VERSION + 1)
    knowledge = _Knowledge([(candidate, faint)], version=VERSION + 1)
    axes = (
        KnowledgeScoreDto(candidate.reference, 0.9, None),
        KnowledgeScoreDto(faint.reference, 0.01, None),
    )
    index = _Index(version=VERSION, axes=axes, items=(candidate, faint))
    observer = _Observer()
    await _candidates(index, graph, knowledge, observer).collect_targets(READER, _pinned(meeting))
    count = len(meeting.current_items)
    assert observer.reports == [
        TargetCollectionReportDto(
            count, recollections=1, measured=2 * count, eligible=count, candidates=count, targets=1
        )
    ]


class _FailingOnRecollection(_Index):
    """첫 번째로 잴 때는 교체가 색인을 옮기고, 다시 모아 두 번째로 잴 때는 `error` 로 실패합니다."""

    def __init__(self, error: BaseException) -> None:
        super().__init__(version=VERSION, moves=(None,))
        self.error = error

    async def find_eligible_scores(
        self, project_id: Tsid, proposals: tuple[MeetingProposalDto, ...], floor: ScoreFloorDto
    ) -> EligibleScoresDto:
        if self.queries:
            raise self.error
        return await super().find_eligible_scores(project_id, proposals, floor)


@pytest.mark.parametrize(
    ("error", "outcome", "error_type"),
    [
        (KnowledgeReadError(KnowledgeReadFailure.ACCESS_DENIED), "failure", "ACCESS_DENIED"),
        (asyncio.CancelledError(), "cancelled", "CancelledError"),
        (ValueError("벡터 수가 다릅니다"), "failure", "ValueError"),
    ],
)
async def test_다시_모은_뒤_실패하면_다시_모은_횟수와_결과_오류_유형을_보고하고_그대로_올립니다(
    meeting: MeetingInputDto,
    error: BaseException,
    outcome: Literal["failure", "cancelled"],
    error_type: str,
) -> None:
    observer = _Observer()
    knowledge = _Knowledge([(item(1),)], version=VERSION + 1)
    candidates = _candidates(
        _FailingOnRecollection(error), FakeKnowledgeGraph((), ()), knowledge, observer
    )
    with pytest.raises(type(error)):
        await candidates.collect_targets(READER, _pinned(meeting))
    assert observer.reports == [
        TargetCollectionReportDto(
            len(meeting.current_items), 1, outcome=outcome, error_type=error_type
        )
    ]


async def test_다시_모으는_상한을_넘은_충돌을_실패로_보고합니다(meeting: MeetingInputDto) -> None:
    candidate = item(1)
    graph = FakeKnowledgeGraph((candidate,), (), approval_version=VERSION + 2)
    knowledge = _Knowledge([(candidate,)], version=VERSION + 1)
    index = _Index(
        version=VERSION,
        axes=(KnowledgeScoreDto(candidate.reference, 0.9, None),),
        items=(candidate,),
    )
    observer = _Observer()
    with pytest.raises(KnowledgeReadError):
        await _candidates(index, graph, knowledge, observer, max_recollections=1).collect_targets(
            READER, _pinned(meeting)
        )
    assert observer.reports == [
        TargetCollectionReportDto(
            len(meeting.current_items), 1, outcome="failure", error_type="CONFLICT"
        )
    ]


async def test_보고에_다시_모은_시도까지_포함한_경과_시간을_싣습니다(
    meeting: MeetingInputDto,
) -> None:
    candidate = item(1)
    graph = FakeKnowledgeGraph((candidate,), (), approval_version=VERSION + 1)
    knowledge = _Knowledge([(candidate,)], version=VERSION + 1)
    index = _Index(
        version=VERSION,
        axes=(KnowledgeScoreDto(candidate.reference, 0.9, None),),
        items=(candidate,),
    )
    observer = _Observer()
    ticks = iter((10.0, 12.5))
    await _candidates(
        index, graph, knowledge, observer, monotonic=lambda: next(ticks)
    ).collect_targets(READER, _pinned(meeting))
    assert [(report.recollections, report.elapsed_ms) for report in observer.reports] == [
        (1, 2500.0)
    ]
