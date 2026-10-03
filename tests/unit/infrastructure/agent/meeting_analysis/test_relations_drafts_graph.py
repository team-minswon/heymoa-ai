"""RELATIONS 세 갈래 그래프입니다. 셋이 함께 돌고, 선택 갈래 실패는 관계를 날리지 않습니다."""

import asyncio
from typing import Any

import pytest

from heymoa.application.dto.meeting_analysis.assignment import AssignmentDrafts
from heymoa.application.dto.meeting_analysis.input import MeetingInput
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJob
from heymoa.application.dto.meeting_analysis.project_relation import ProjectRelationInput
from heymoa.application.dto.meeting_analysis.refinement import RefinedRelations, RefinementReport
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.dto.project_knowledge import KnowledgeReader
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget
from heymoa.infrastructure.agent.analysis.relations_drafts_graph import LangGraphRelationsDrafts

_REFINED = RefinedRelations((), RefinementReport(0, 0, 0, 0, (), 0, (), 0))


def _job(inputs: MeetingInput) -> MeetingAnalysisJob:
    return MeetingAnalysisJob(
        Tsid(400),
        Tsid(401),
        inputs,
        "input-1",
        frozenset({AnalysisRegion.RELATIONS}),
        CallbackTarget("https://server.test/callback", None),
        KnowledgeReader(Tsid(1), Tsid(2)),
    )


class _Branches:
    """세 갈래의 대역입니다. `barrier` 가 있으면 셋이 모두 들어올 때까지 각자 기다립니다."""

    def __init__(
        self,
        barrier: asyncio.Barrier | None = None,
        assignments_error: Exception | None = None,
        targets_error: Exception | None = None,
    ) -> None:
        self.barrier = barrier
        self.assignments_error = assignments_error
        self.targets_error = targets_error

    async def _meet(self) -> None:
        if self.barrier is not None:
            await self.barrier.wait()

    async def refine_relations(self, inputs: MeetingInput, run_id: Tsid) -> RefinedRelations:
        await self._meet()
        return _REFINED

    async def generate_assignments(self, *args: Any) -> AssignmentDrafts:
        await self._meet()
        if self.assignments_error is not None:
            raise self.assignments_error
        return AssignmentDrafts(())

    async def collect_targets(
        self, reader: KnowledgeReader, inputs: MeetingInput
    ) -> ProjectRelationInput:
        await self._meet()
        if self.targets_error is not None:
            raise self.targets_error
        return ProjectRelationInput(inputs, (), (), ())

    async def generate_evaluation(self, *args: Any) -> Any:
        raise AssertionError("RELATIONS 갈래는 평가를 부르지 않습니다")

    async def generate_project_relations(self, *args: Any) -> Any:
        raise AssertionError("대비할 항목이 없으면 모델을 부르지 않습니다")


def _drafts(branches: _Branches) -> LangGraphRelationsDrafts:
    return LangGraphRelationsDrafts(branches, branches, branches, 3)


async def test_세_갈래는_서로를_기다리지_않고_함께_돕니다(meeting: MeetingInput) -> None:
    """차례로 돌면 첫 갈래가 나머지 둘을 영영 기다려 시간 초과입니다."""
    branches = _Branches(barrier=asyncio.Barrier(3))
    drafts = await asyncio.wait_for(_drafts(branches).generate_drafts(_job(meeting)), timeout=1)
    assert drafts.relations is _REFINED


@pytest.mark.parametrize(
    "branches",
    [_Branches(assignments_error=RuntimeError("담당")), _Branches(targets_error=OSError("후보"))],
    ids=["담당·기한 실패", "후보 모으기 실패"],
)
async def test_선택_갈래가_실패해도_관계는_남습니다(
    meeting: MeetingInput, branches: _Branches
) -> None:
    drafts = await _drafts(branches).generate_drafts(_job(meeting))
    assert (drafts.relations, drafts.assignments, drafts.project_relations.relations) == (
        _REFINED,
        AssignmentDrafts(()),
        (),
    )


async def test_관계_다듬기_실패는_그대로_올립니다(meeting: MeetingInput) -> None:
    class Failing(_Branches):
        async def refine_relations(self, inputs: MeetingInput, run_id: Tsid) -> RefinedRelations:
            raise RuntimeError("다듬기")

    branches = Failing()
    with pytest.raises(RuntimeError, match="다듬기"):
        await LangGraphRelationsDrafts(branches, branches, branches, 3).generate_drafts(
            _job(meeting)
        )


async def test_갈래별_시간을_회의마다_한_번_넘깁니다(meeting: MeetingInput) -> None:
    reports: list[frozenset[str]] = []
    branches = _Branches()
    drafts = LangGraphRelationsDrafts(
        branches,
        branches,
        branches,
        3,
        lambda _run, seconds: reports.append(frozenset(seconds)),
    )
    await drafts.generate_drafts(_job(meeting))
    assert reports == [frozenset({"relations", "assignments", "project"})]
