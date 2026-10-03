"""RELATIONS 영역의 세 갈래 그래프. 서로의 결과를 읽지 않아 한 단계에서 함께 돕니다.

    START ─┬─ 관계 다듬기 ───┬→ END
           ├─ 담당·기한 ─────┤
           └─ 프로젝트 대비 ─┘

담당·기한과 프로젝트 대비는 실패를 빈 초안으로 줄이는 application 함수를 부릅니다. 다듬기 실패와 바깥
취소는 그대로 올립니다(`docs/decisions/2026-10-01-dag-flows-use-langgraph.md`).
"""

from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from heymoa.application.dto.meeting_analysis.assignment import AssignmentDraftsDto
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJobDto
from heymoa.application.dto.meeting_analysis.project_relation import (
    ProjectRelationDraftsDto,
    ProjectRelationInputDto,
)
from heymoa.application.dto.meeting_analysis.refinement import RefinedRelationsDto
from heymoa.application.dto.meeting_analysis.relations_drafts import RelationsDraftsDto
from heymoa.application.interfaces.meeting_analysis import (
    MeetingGenerator,
    ProjectRelationTargets,
    RelationRefiner,
)
from heymoa.application.services.meeting_analysis.relations.generation import (
    generate_assignment_drafts,
    generate_project_drafts,
)
from heymoa.infrastructure.observability.step_timing import StepReport, timed, timing_steps

__all__ = ["LangGraphRelationsDrafts"]


class _State(TypedDict, total=False):
    job: MeetingAnalysisJobDto
    relations: RefinedRelationsDto
    assignments: AssignmentDraftsDto
    project: tuple[ProjectRelationInputDto, ProjectRelationDraftsDto]


class LangGraphRelationsDrafts:
    def __init__(
        self,
        generator: MeetingGenerator,
        refiner: RelationRefiner,
        projects: ProjectRelationTargets,
        assignment_window: int,
        report_steps: StepReport = lambda _run, _seconds: None,
    ) -> None:
        """`assignment_window` 는 할 일 인용 발화 앞뒤로 함께 싣는 발화 수입니다.

        `report_steps` 는 갈래별 시간을 관측에 넘깁니다. 영역 시간은 가장 느린 갈래가 정합니다.
        """
        self._graph = _build_graph(generator, refiner, projects, assignment_window)
        self._report_steps = report_steps

    async def generate_drafts(self, job: MeetingAnalysisJobDto) -> RelationsDraftsDto:
        async with timing_steps(self._report_steps, job.run_id):
            state = await self._graph.ainvoke(
                {"job": job}, {"run_name": "meeting-relations-drafts"}
            )
        project, project_relations = state["project"]
        return RelationsDraftsDto(
            state["relations"], state["assignments"], project, project_relations
        )


def _build_graph(
    generator: MeetingGenerator,
    refiner: RelationRefiner,
    projects: ProjectRelationTargets,
    assignment_window: int,
) -> Any:
    async def relations(state: _State) -> _State:
        job = state["job"]
        return {"relations": await refiner.refine_relations(job.inputs, job.run_id)}

    async def assignments(state: _State) -> _State:
        drafts = await generate_assignment_drafts(generator, state["job"], assignment_window)
        return {"assignments": drafts}

    async def project(state: _State) -> _State:
        return {"project": await generate_project_drafts(generator, projects, state["job"])}

    graph = StateGraph(_State)
    for name, node in (
        ("relations", relations),
        ("assignments", assignments),
        ("project", project),
    ):
        graph.add_node(name, timed(name, node))
        graph.add_edge(START, name)
        graph.add_edge(name, END)
    return graph.compile()
