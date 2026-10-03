"""프로젝트 두 자리가 운영과 같은 순서로 생성기와 선별을 부르는지 봅니다. 생성기는 대역입니다."""

from dataclasses import replace

from benchmarks.project.cases import read_relation_case, read_summary_case
from benchmarks.project.run import relate, summarize
from heymoa.application.dto.meeting_analysis.project_relation import (
    ProjectRelationDraftDto,
    ProjectRelationDraftsDto,
    ProjectRelationInputDto,
)
from heymoa.application.dto.project_analysis.input import ProjectSnapshotDto
from heymoa.application.dto.project_analysis.job import ProjectFailureDto
from heymoa.application.dto.project_analysis.summary import ProjectSummaryDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.meeting_relation import RelationJudgment
from heymoa.domain.value_objects.project_relation import ProjectRelationKind
from tests.paths import DATASETS

RELATIONS = DATASETS / "samples" / "synthetic-meeting-project-relation-cases-26"
SUMMARIES = DATASETS / "samples" / "synthetic-project-summary-cases-24"
RUN_ID = Tsid(9)


class _RelationGenerator:
    def __init__(self, drafts: ProjectRelationDraftsDto) -> None:
        self.calls: list[ProjectRelationInputDto] = []
        self._drafts = drafts

    async def generate_project_relations(
        self, inputs: ProjectRelationInputDto, run_id: Tsid
    ) -> ProjectRelationDraftsDto:
        self.calls.append(inputs)
        return self._drafts


class _SummaryGenerator:
    def __init__(self) -> None:
        self.calls = 0

    async def summarize(self, project: ProjectSnapshotDto, run_id: Tsid) -> ProjectSummaryDto:
        self.calls += 1
        raise AssertionError("부르지 않아야 합니다")


_REPLACES = ProjectRelationDraftDto(
    ProjectRelationKind.REPLACES, "D1", 1, RelationJudgment.PROPOSED, "바꿨습니다", None, (4,)
)
_WRONG_DIRECTION = replace(_REPLACES, kind=ProjectRelationKind.COMPLETES)


async def test_도착_항목이_있으면_관계_생성기를_한_번_부른다() -> None:
    generator = _RelationGenerator(ProjectRelationDraftsDto((_REPLACES,), ()))
    await relate(read_relation_case(RELATIONS / "01-orbit-price-replaces.json"), generator, RUN_ID)
    assert len(generator.calls) == 1


async def test_생성한_초안을_제품_선별로_거른다() -> None:
    generator = _RelationGenerator(ProjectRelationDraftsDto((_REPLACES, _WRONG_DIRECTION), ()))
    case = read_relation_case(RELATIONS / "01-orbit-price-replaces.json")
    screening = await relate(case, generator, RUN_ID)
    assert [relation.kind for relation in screening.relations] == [ProjectRelationKind.REPLACES]


async def test_도착_항목이_없으면_관계_생성기를_부르지_않는다() -> None:
    generator = _RelationGenerator(ProjectRelationDraftsDto((_REPLACES,), ()))
    case = read_relation_case(RELATIONS / "01-orbit-price-replaces.json")
    empty = replace(case, inputs=ProjectRelationInputDto(case.inputs.meeting, (), (), ()))
    await relate(empty, generator, RUN_ID)
    assert generator.calls == []


async def test_불완전한_스냅숏은_모델_없이_새_원본을_요구한다() -> None:
    result = await summarize(
        read_summary_case(SUMMARIES / "17-incomplete-empty.json"), _SummaryGenerator(), RUN_ID
    )
    assert isinstance(result, ProjectFailureDto) and result.code == "NEW_SOURCE_REQUIRED"


async def test_설명할_원본이_없으면_모델_없이_요약_불가를_낸다() -> None:
    generator = _SummaryGenerator()
    await summarize(read_summary_case(SUMMARIES / "03-empty-null.json"), generator, RUN_ID)
    assert generator.calls == 0
