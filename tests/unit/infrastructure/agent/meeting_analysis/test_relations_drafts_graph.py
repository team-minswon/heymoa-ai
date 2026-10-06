"""RELATIONS 두 갈래 그래프입니다. 둘이 함께 돌고, 한 갈래의 실패는 다른 갈래를 날리지 않습니다."""

import asyncio
from typing import Any, NoReturn

import pytest

from heymoa.application.dto.meeting_analysis.assignment import AssignmentDraftsDto
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJobDto
from heymoa.application.dto.meeting_analysis.project_relation import ProjectRelationInputDto
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.dto.project_knowledge import KnowledgeReaderDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget
from heymoa.infrastructure.agent.analysis.relations_drafts_graph import LangGraphRelationsDrafts


def _job(inputs: MeetingInputDto) -> MeetingAnalysisJobDto:
    return MeetingAnalysisJobDto(
        Tsid(400),
        Tsid(401),
        inputs,
        "input-1",
        frozenset({AnalysisRegion.RELATIONS}),
        CallbackTarget("https://server.test/callback", None),
        KnowledgeReaderDto(Tsid(1), Tsid(2)),
    )


class _Branches:
    """두 갈래의 대역입니다. `barrier` 가 있으면 둘이 모두 들어올 때까지 각자 기다립니다."""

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

    async def generate_assignments(self, *args: Any) -> AssignmentDraftsDto:
        await self._meet()
        if self.assignments_error is not None:
            raise self.assignments_error
        return AssignmentDraftsDto(())

    async def collect_targets(
        self, reader: KnowledgeReaderDto, inputs: MeetingInputDto
    ) -> ProjectRelationInputDto:
        await self._meet()
        if self.targets_error is not None:
            raise self.targets_error
        return ProjectRelationInputDto(inputs, (), (), ())

    async def generate_project_relations(self, *args: Any) -> Any:
        raise AssertionError("대비할 항목이 없으면 모델을 부르지 않습니다")


def _drafts(branches: _Branches) -> LangGraphRelationsDrafts:
    return LangGraphRelationsDrafts(branches, branches, 3)


async def test_두_갈래는_서로를_기다리지_않고_함께_돕니다(meeting: MeetingInputDto) -> None:
    """차례로 돌면 첫 갈래가 나머지를 영영 기다려 시간 초과입니다."""
    branches = _Branches(barrier=asyncio.Barrier(2))
    drafts = await asyncio.wait_for(_drafts(branches).generate_drafts(_job(meeting)), timeout=1)
    assert drafts.assignments == AssignmentDraftsDto(())


@pytest.mark.parametrize(
    "branches",
    [_Branches(assignments_error=RuntimeError("담당")), _Branches(targets_error=OSError("후보"))],
    ids=["담당·기한 실패", "후보 모으기 실패"],
)
async def test_한_갈래가_실패해도_빈_초안으로_줄입니다(
    meeting: MeetingInputDto, branches: _Branches
) -> None:
    drafts = await _drafts(branches).generate_drafts(_job(meeting))
    assert (drafts.assignments, drafts.project_relations.relations) == (AssignmentDraftsDto(()), ())


async def test_갈래별_시간을_회의마다_한_번_넘깁니다(meeting: MeetingInputDto) -> None:
    reports: list[frozenset[str]] = []
    branches = _Branches()
    drafts = LangGraphRelationsDrafts(
        branches, branches, 3, lambda _run, seconds: reports.append(frozenset(seconds))
    )
    await drafts.generate_drafts(_job(meeting))
    assert reports == [frozenset({"assignments", "project"})]


class _Hanging(_Branches):
    """두 갈래가 들어와 멈춥니다. 취소되면 갈래 이름을 `cancelled` 에 남깁니다."""

    def __init__(self) -> None:
        super().__init__()
        self.entered = asyncio.Barrier(3)
        self.cancelled: set[str] = set()

    async def _hang(self, name: str) -> NoReturn:
        await self.entered.wait()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.cancelled.add(name)
            raise
        raise AssertionError("아무도 깨우지 않습니다")

    async def generate_assignments(self, *args: Any) -> AssignmentDraftsDto:
        await self._hang("assignments")

    async def collect_targets(
        self, reader: KnowledgeReaderDto, inputs: MeetingInputDto
    ) -> ProjectRelationInputDto:
        await self._hang("project")


async def _cancel_while_hanging(
    branches: _Hanging, job: MeetingAnalysisJobDto
) -> asyncio.Task[Any]:
    task = asyncio.create_task(_drafts(branches).generate_drafts(job))
    await asyncio.wait_for(branches.entered.wait(), timeout=1)
    task.cancel()
    await asyncio.wait({task}, timeout=1)
    return task


async def test_바깥_취소는_빈_초안으로_삼키지_않고_그대로_올립니다(
    meeting: MeetingInputDto,
) -> None:
    """취소를 빈 초안으로 바꾸면 한 판 기한을 넘긴 회의가 끝난 영역처럼 보입니다."""
    task = await _cancel_while_hanging(_Hanging(), _job(meeting))
    assert task.cancelled()


async def test_바깥_취소는_두_갈래를_모두_멈춥니다(meeting: MeetingInputDto) -> None:
    """취소된 회의의 갈래가 뒤에 남아 돌면 모델 호출이 계속 과금됩니다."""
    branches = _Hanging()
    await _cancel_while_hanging(branches, _job(meeting))
    assert branches.cancelled == {"assignments", "project"}
