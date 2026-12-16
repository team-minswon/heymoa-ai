import asyncio
import json
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal

import httpx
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

from heymoa.application.dto.knowledge_graph import FrontierExpansionDto, FrontierReadDto
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto, MeetingProposalDto
from heymoa.application.dto.meeting_analysis.report import TargetCollectionReportDto
from heymoa.application.dto.project_analysis.input import ApprovedItemDto, ApprovedReferenceDto
from heymoa.application.dto.project_knowledge import (
    KnowledgeChangesDto,
    KnowledgeChangesReadDto,
    KnowledgeReaderDto,
    KnowledgeReadError,
    KnowledgeReadFailure,
)
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.knowledge.project_knowledge_index import (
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
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.task import TaskStatus
from heymoa.infrastructure.server.knowledge_graph import HttpKnowledgeGraph


class _Changes:
    """서버에 바뀐 것이 없습니다. 색인이 요청 버전보다 뒤처졌을 때만 읽힙니다."""

    def __init__(self) -> None:
        self.reads: list[KnowledgeChangesReadDto] = []

    async def read_changes(
        self, reader: KnowledgeReaderDto, query: KnowledgeChangesReadDto
    ) -> KnowledgeChangesDto:
        self.reads.append(query)
        return KnowledgeChangesDto(VERSION, (), (), None)


class _Index:
    def __init__(
        self,
        version: int | None = None,
        axes: tuple[KnowledgeScoreDto, ...] = (),
        items: tuple[ApprovedItemDto, ...] = (),
        by_content: dict[str, tuple[KnowledgeScoreDto, ...]] | None = None,
    ) -> None:
        self.version = version
        self.axes = axes
        self.items = items
        self.by_content = by_content
        """명제 문장마다 따로 잴 축입니다. 주면 여기 없는 명제는 아무 축도 넘지 않습니다."""
        self.queries: list[tuple[str, ...]] = []

    async def find_version(self, project_id: Tsid) -> int | None:
        return self.version

    async def apply_changes(
        self,
        project_id: Tsid,
        approval_version: int,
        items: tuple[ApprovedItemDto, ...],
        ended: tuple[Tsid, ...],
    ) -> bool:
        raise AssertionError("서버에 바뀐 것이 없습니다")

    async def advance_version(self, project_id: Tsid, approval_version: int) -> None:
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
        per_query = tuple(
            tuple(
                axes
                for axes in self._axes_of(query)
                if axes.surface >= floor.surface
                or (axes.semantic is not None and axes.semantic >= floor.semantic)
            )
            for query in queries
        )
        return EligibleScoresDto(per_query, len(queries) * len(self.items or self.axes))

    def _axes_of(self, query: str) -> tuple[KnowledgeScoreDto, ...]:
        if self.by_content is None:
            return self.axes
        return self.by_content.get(query, ())


class _Observer:
    def __init__(self) -> None:
        self.reports: list[TargetCollectionReportDto] = []

    def report_collection(self, report: TargetCollectionReportDto) -> None:
        self.reports.append(report)


def _candidates(
    index: _Index,
    graph: FakeKnowledgeGraph,
    observer: _Observer | None = None,
    monotonic: Callable[[], float] = lambda: 0.0,
    **overrides: int | float,
) -> ProjectCandidateService:
    values: dict[str, int | float] = {
        "max_candidates": 5,
        "trigram_threshold": 0.05,
        "semantic_threshold": 0.0,
        "expansion_depth": 1,
        "max_source_proposals": 30,
        "index_embedding_batch": 8,
        "index_conflict_attempts": 3,
    }
    return ProjectCandidateService(
        ProjectIndexSyncService(_Changes(), index, 3),
        index,
        GraphRetriever(graph, policy()),
        ProjectCandidatePolicy.model_validate({**values, **overrides}),
        observer or _Observer(),
        monotonic=monotonic,
    )


def _pinned(meeting: MeetingInputDto) -> MeetingInputDto:
    return replace(meeting, project_id=PROJECT, approval_version=VERSION)


async def test_완료된_현재_할_일만_있으면_승격_후보도_조회하지_않습니다(
    meeting: MeetingInputDto,
) -> None:
    task = next(p for p in meeting.current_items if p.kind is ProposalKind.ACTION_ITEM)
    inputs = replace(_pinned(meeting), proposals=(replace(task, task_status=TaskStatus.COMPLETED),))
    index = _Index(version=VERSION)
    await _candidates(index, FakeKnowledgeGraph((), ())).collect_targets(READER, inputs)

    assert index.queries == []


async def test_철회한_명제는_후보_질의에_싣지_않습니다(meeting: MeetingInputDto) -> None:
    index = _Index(version=VERSION)
    await _candidates(index, FakeKnowledgeGraph((), ())).collect_targets(READER, _pinned(meeting))
    assert "로컬 캐시를 사용합니다." not in index.queries[0]


async def test_주요_종류가_아닌_명제는_견주지_않습니다(meeting: MeetingInputDto) -> None:
    """fixture 의 할 일 「회의실을 예약합니다.」를 인사이트로 바꿉니다."""
    proposals = tuple(
        replace(proposal, kind=ProposalKind.INSIGHT)
        if proposal.content == "회의실을 예약합니다."
        else proposal
        for proposal in meeting.proposals
    )
    index = _Index(version=VERSION)
    await _candidates(index, FakeKnowledgeGraph((), ())).collect_targets(
        READER, _pinned(replace(meeting, proposals=proposals))
    )
    assert "회의실을 예약합니다." not in index.queries[0]


async def test_후보가_가까운_명제만_상한까지_출발로_남깁니다(meeting: MeetingInputDto) -> None:
    close, far = item(1), item(2)
    index = _Index(
        version=VERSION,
        items=(close, far),
        by_content={
            "캐시를 적용합니다.": (KnowledgeScoreDto(far.reference, 0.2, 0.4),),
            "서버 캐시를 도입합니다.": (KnowledgeScoreDto(close.reference, 0.9, 0.9),),
        },
    )
    collected = await _candidates(
        index, FakeKnowledgeGraph((close, far), ()), max_source_proposals=1
    ).collect_targets(READER, _pinned(meeting))
    assert [source.proposal.id for source in collected.sources] == [Tsid(2)]


async def test_후보가_없는_명제는_출발로_싣지_않고_회의_순서를_지킵니다(
    meeting: MeetingInputDto,
) -> None:
    close, far = item(1), item(2)
    index = _Index(
        version=VERSION,
        items=(close, far),
        by_content={
            "캐시를 적용합니다.": (KnowledgeScoreDto(far.reference, 0.2, 0.4),),
            "서버 캐시를 도입합니다.": (KnowledgeScoreDto(close.reference, 0.9, 0.9),),
        },
    )
    collected = await _candidates(index, FakeKnowledgeGraph((close, far), ())).collect_targets(
        READER, _pinned(meeting)
    )
    assert [source.proposal.id for source in collected.sources] == [Tsid(2), Tsid(3)]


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
    assert (collected.targets, index.queries) == ((), [])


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


async def test_관계_확장은_승인_버전을_고정하지_않습니다(meeting: MeetingInputDto) -> None:
    candidate = item(1)
    graph = FakeKnowledgeGraph((candidate,), ())
    index = _Index(
        version=VERSION,
        axes=(KnowledgeScoreDto(candidate.reference, 0.9, None),),
        items=(candidate,),
    )
    await _candidates(index, graph).collect_targets(READER, _pinned(meeting))
    assert [query.approval_version for query in graph.queries] == [None]


async def test_모으는_도중_승인_버전이_올라도_다시_모으지_않습니다(
    meeting: MeetingInputDto,
) -> None:
    candidate = item(1)
    graph = FakeKnowledgeGraph((candidate,), (), approval_version=VERSION + 1)
    index = _Index(
        version=VERSION,
        axes=(KnowledgeScoreDto(candidate.reference, 0.9, None),),
        items=(candidate,),
    )
    collected = await _candidates(index, graph).collect_targets(READER, _pinned(meeting))
    assert (
        len(index.queries),
        len(graph.queries),
        [target.reference for target in collected.targets],
    ) == (1, 1, [candidate.reference])


async def test_서버_거절은_그대로_전파합니다(meeting: MeetingInputDto) -> None:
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


async def test_견준_명제_출발_문턱_후보_도착_수를_보고합니다(meeting: MeetingInputDto) -> None:
    candidate, faint = item(1), item(2)
    axes = (
        KnowledgeScoreDto(candidate.reference, 0.9, None),
        KnowledgeScoreDto(faint.reference, 0.01, None),
    )
    index = _Index(version=VERSION, axes=axes, items=(candidate, faint))
    observer = _Observer()
    await _candidates(
        index, FakeKnowledgeGraph((candidate,), ()), observer=observer, max_source_proposals=2
    ).collect_targets(READER, _pinned(meeting))
    count = len(meeting.current_items)
    assert observer.reports == [
        TargetCollectionReportDto(
            count, measured=2 * count, eligible=count, sources=2, candidates=2, targets=1
        )
    ]


class _Failing(_Index):
    def __init__(self, error: BaseException) -> None:
        super().__init__(version=VERSION)
        self.error = error

    async def find_eligible_scores(
        self, project_id: Tsid, proposals: tuple[MeetingProposalDto, ...], floor: ScoreFloorDto
    ) -> EligibleScoresDto:
        raise self.error


@pytest.mark.parametrize(
    ("error", "outcome", "error_type"),
    [
        (KnowledgeReadError(KnowledgeReadFailure.ACCESS_DENIED), "failure", "ACCESS_DENIED"),
        (asyncio.CancelledError(), "cancelled", "CancelledError"),
        (ValueError("벡터 수가 다릅니다"), "failure", "ValueError"),
    ],
)
async def test_실패하면_결과와_오류_유형을_보고하고_그대로_올립니다(
    meeting: MeetingInputDto,
    error: BaseException,
    outcome: Literal["failure", "cancelled"],
    error_type: str,
) -> None:
    observer = _Observer()
    candidates = _candidates(_Failing(error), FakeKnowledgeGraph((), ()), observer=observer)
    with pytest.raises(type(error)):
        await candidates.collect_targets(READER, _pinned(meeting))
    assert observer.reports == [
        TargetCollectionReportDto(
            len(meeting.current_items), outcome=outcome, error_type=error_type
        )
    ]


async def test_보고에_모으기_전체의_경과_시간을_싣습니다(meeting: MeetingInputDto) -> None:
    observer = _Observer()
    ticks = iter((10.0, 12.5))
    await _candidates(
        _Index(version=VERSION),
        FakeKnowledgeGraph((), ()),
        observer=observer,
        monotonic=lambda: next(ticks),
    ).collect_targets(READER, _pinned(meeting))
    assert [report.elapsed_ms for report in observer.reports] == [2500.0]


class _WaitingIndex(_Index):
    """도착 항목을 읽는 동안 관계 확장이 시작되기를 기다립니다. 차례로 부르면 끝나지 않습니다."""

    def __init__(self, started: asyncio.Event, **values: Any) -> None:
        super().__init__(**values)
        self.started = started

    async def find_all_by_references(
        self, project_id: Tsid, references: tuple[ApprovedReferenceDto, ...]
    ) -> tuple[ApprovedItemDto, ...]:
        await self.started.wait()
        return await super().find_all_by_references(project_id, references)


@dataclass
class _SignalingGraph(FakeKnowledgeGraph):
    started: asyncio.Event = field(default_factory=asyncio.Event)

    async def expand_frontier(
        self, reader: KnowledgeReaderDto, query: FrontierReadDto
    ) -> FrontierExpansionDto:
        self.started.set()
        return await super().expand_frontier(reader, query)


async def test_도착_항목_읽기와_관계_확장을_함께_돌립니다(meeting: MeetingInputDto) -> None:
    candidate = item(1)
    graph = _SignalingGraph((candidate,), ())
    index = _WaitingIndex(
        graph.started,
        version=VERSION,
        axes=(KnowledgeScoreDto(candidate.reference, 0.9, None),),
        items=(candidate,),
    )
    collected = await asyncio.wait_for(
        _candidates(index, graph).collect_targets(READER, _pinned(meeting)), timeout=1
    )
    assert [target.reference for target in collected.targets] == [candidate.reference]


_RELATIONS_FIXTURE = (
    Path(__file__).resolve().parents[3] / "fixtures/knowledge_graph/relations.json"
).read_text()


async def test_색인보다_서버_revision_이_오른_후보는_서버의_현재_항목_하나로_실립니다(
    meeting: MeetingInputDto,
) -> None:
    """실제 서버 어댑터를 지나갑니다. 색인은 할 일을 revision 1 로, 서버는 revision 2 로 압니다."""
    body = json.loads(_RELATIONS_FIXTURE)
    task_id = parse_tsid("0HZX2K7M9Q4AN")
    stale = replace(item(1), reference=ApprovedReferenceDto(task_id, 1))
    index = _Index(
        version=VERSION, axes=(KnowledgeScoreDto(stale.reference, 0.9, None),), items=(stale,)
    )
    async with httpx.AsyncClient(
        base_url="https://server",
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=body)),
    ) as client:
        service = ProjectCandidateService(
            ProjectIndexSyncService(_Changes(), index, 3),
            index,
            GraphRetriever(HttpKnowledgeGraph(client), policy()),
            ProjectCandidatePolicy.model_validate(
                {
                    "max_candidates": 5,
                    "trigram_threshold": 0.05,
                    "semantic_threshold": 0.0,
                    "expansion_depth": 1,
                    "max_source_proposals": 30,
                    "index_embedding_batch": 8,
                    "index_conflict_attempts": 3,
                }
            ),
            _Observer(),
        )
        collected = await service.collect_targets(
            READER,
            replace(meeting, project_id=parse_tsid("0HZX2K7M9Q4AE"), approval_version=VERSION),
        )
    current = ApprovedReferenceDto(task_id, 2)
    assert (
        [target.reference for target in collected.targets].count(current),
        any(
            target.reference.id == task_id and target.reference.revision == 1
            for target in collected.targets
        ),
        collected.sources[0].candidates,
        len(collected.relations),
    ) == (1, False, (current,), 2)


async def test_의미_점수가_NaN_인_후보는_의미_축이_없는_것으로_줄_세웁니다(
    meeting: MeetingInputDto,
) -> None:
    """영벡터의 코사인은 NaN 입니다. 값으로 비교하면 회의 앞쪽의 「서버 캐시를 도입합니다.」가 의미 축 1위에
    섭니다."""
    blank, close = item(1), item(2)
    index = _Index(
        version=VERSION,
        items=(blank, close),
        by_content={
            "서버 캐시를 도입합니다.": (KnowledgeScoreDto(blank.reference, 0.9, float("nan")),),
            "캐시를 적용합니다.": (KnowledgeScoreDto(close.reference, 0.2, 0.4),),
        },
    )
    collected = await _candidates(
        index, FakeKnowledgeGraph((blank, close), ()), max_source_proposals=1
    ).collect_targets(READER, _pinned(meeting))
    assert [source.proposal.id for source in collected.sources] == [Tsid(3)]
