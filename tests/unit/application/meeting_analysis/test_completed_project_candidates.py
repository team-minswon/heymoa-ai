from dataclasses import replace
from unittest.mock import AsyncMock, Mock

from tests.unit.application.knowledge_graph.graph_double import (
    READER,
    VERSION,
    FakeKnowledgeGraph,
    item,
    relation,
)
from tests.unit.application.meeting_analysis.test_project_candidates import (
    _candidates,
    _Index,
    _Observer,
    _pinned,
)

from heymoa.application.dto.knowledge_graph import TraversalResultDto
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.interfaces.knowledge.graph import GraphTraverser
from heymoa.application.interfaces.knowledge.project_knowledge_index import (
    KnowledgeScoreDto,
    ProjectIndexCatchUp,
)
from heymoa.application.services.project_analysis.project_candidate_service import (
    ProjectCandidateService,
)
from heymoa.domain.value_objects.knowledge_graph import TraversalOutcome
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.task import TaskStatus
from heymoa.infrastructure.policies.loading import load_policies


async def test_색인에서_완료된_할_일을_읽어도_모델_대상으로_보내지_않습니다(
    meeting: MeetingInputDto,
) -> None:
    completed = replace(item(1), kind=ProposalKind.ACTION_ITEM, task_status=TaskStatus.COMPLETED)
    index = _Index(
        version=VERSION,
        items=(completed,),
        axes=(KnowledgeScoreDto(completed.reference, 0.9, 0.9),),
    )
    result = await _candidates(index, FakeKnowledgeGraph((completed,), ())).collect_targets(
        READER,
        _pinned(meeting),
    )

    assert (result.targets, [ref for source in result.sources for ref in source.candidates]) == (
        (),
        [],
    )


async def test_서버의_새_판이_완료면_옛_색인의_열린_할_일로_되살리지_않습니다(
    meeting: MeetingInputDto,
) -> None:
    opened = replace(item(1), kind=ProposalKind.ACTION_ITEM, task_status=TaskStatus.OPEN)
    completed = replace(
        opened, reference=replace(opened.reference, revision=2), task_status=TaskStatus.COMPLETED
    )
    neighbor = item(2)
    graph = Mock(spec=GraphTraverser)
    graph.traverse = AsyncMock(
        return_value=TraversalResultDto(
            None,
            TraversalOutcome.COMPLETE,
            (completed, neighbor),
            (relation(10, completed, neighbor),),
            (),
            1,
            1,
            1,
            1,
        )
    )
    sync = Mock(spec=ProjectIndexCatchUp)
    sync.catch_up = AsyncMock()
    index = _Index(
        version=VERSION,
        items=(opened,),
        axes=(KnowledgeScoreDto(opened.reference, 0.9, 0.9),),
    )
    service = ProjectCandidateService(
        sync,
        index,
        graph,
        load_policies().meeting_analysis.project_candidates,
        _Observer(),
    )
    result = await service.collect_targets(READER, _pinned(meeting))

    assert (
        tuple(target.reference for target in result.targets),
        result.relations,
        tuple(ref for source in result.sources for ref in source.candidates),
    ) == ((neighbor.reference,), (), ())
