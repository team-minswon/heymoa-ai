"""이번 회의 명제 → 프로젝트 항목 관계와 기존 할 일 변경의 구조화 출력입니다.

관계는 종류마다 칸(`replaces`·`mentions`…)이 따로이고, 칸마다 그 종류가 받는 출발 명제 종류의 라벨만
받습니다. 그래서 이슈에서 나가는 대체 같은 조합은 출력이 받지 않습니다. 도착은 `project_items` 의
번호이고 도착 종류는 `screen_project_relations` 가 마지막으로 봅니다. 끝낼 표시와 할 일 상태는 출력에
없습니다 — 코드가 관계 종류 정의에서 붙입니다. enum 필드의 설명은 `$ref` 옆에 둘 수 없어 클래스
docstring 에 둡니다. 출력 한 벌의 중첩 모델이라 한 파일에 둡니다.
"""

from typing import Annotated, Any

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    StrictStr,
    create_model,
)

from heymoa.application.dto.meeting_analysis.project_relation import (
    FieldChangeDto,
    ProjectRelationDraftDto,
    ProjectRelationDraftsDto,
    TaskChangeDraftDto,
)
from heymoa.application.services.meeting_analysis.references import KIND_PREFIXES
from heymoa.domain.value_objects.meeting_relation import RelationJudgment
from heymoa.domain.value_objects.project_relation import SOURCE_KINDS, ProjectRelationKind
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.agent.analysis.outputs.assignment import AssigneeOutput
from heymoa.infrastructure.agent.analysis.outputs.items import ItemListOutput
from heymoa.infrastructure.agent.analysis.outputs.meeting import ProposalLabel

__all__ = ["ProjectRelationOutput"]

STRICT = ConfigDict(extra="forbid")

_SOURCE = "이번 회의 명제 라벨입니다. 예: D1(결정)·T2(할 일)"


class ProjectLinkOutput(BaseModel):
    """이번 회의 명제에서 프로젝트 항목으로 가는 관계 하나입니다. 종류는 담긴 칸이 정하고, judgment 는
    발화 근거가 분명하면 PROPOSED, 애매하면 UNCERTAIN 입니다."""

    model_config = STRICT
    source: ProposalLabel = Field(description=_SOURCE)
    target: StrictInt = Field(description="project_items 의 number")
    judgment: RelationJudgment
    reason: StrictStr
    conditions: StrictStr | None = Field(description="관계가 성립하는 조건. 없으면 null")
    citations: list[StrictInt] = Field(description="판단에 쓴 utterances 번호")

    def to_draft(self, kind: ProjectRelationKind) -> ProjectRelationDraftDto:
        return ProjectRelationDraftDto(
            kind,
            self.source,
            self.target,
            self.judgment,
            self.reason,
            self.conditions,
            tuple(self.citations),
        )


def _link_output(kind: ProjectRelationKind) -> type[ProjectLinkOutput]:
    """그 종류가 받는 출발 명제 종류의 라벨만 `source` 로 받는 관계 모델입니다. 규칙은 종류 정의에서 읽습니다.

    스키마에는 라벨 패턴을 싣고, 받을 때는 라벨 뒤 설명을 걷어 낸 다음 종류 글자만 봅니다 — 패턴을
    검증에 걸면 `D1(결정): …` 처럼 설명을 붙인 관계가 통째로 버려집니다.
    """
    letters = "".join(
        KIND_PREFIXES[source]
        for source in SOURCE_KINDS
        if any(kind.accepts(source, target) for target in ProposalKind)
    )

    def accepts(label: str) -> str:
        if label[:1].upper() not in letters:
            raise ValueError(f"{kind.value} 의 출발은 {letters} 명제입니다")
        return label

    source = Field(
        description=f"출발 명제 라벨입니다. {letters} 로 시작하는 것만 씁니다",
        json_schema_extra={"pattern": rf"^[{letters}][0-9]+$"},
    )
    name = "".join(part.title() for part in kind.value.split("_"))
    return create_model(
        f"{name}Output",
        __base__=ProjectLinkOutput,
        source=(Annotated[ProposalLabel, AfterValidator(accepts)], source),
    )


class AssigneeChangeOutput(BaseModel):
    """담당을 바꿀 때만 적습니다. value 가 null 이면 담당을 비웁니다."""

    model_config = STRICT
    value: AssigneeOutput | None


class DueChangeOutput(BaseModel):
    """기한을 바꿀 때만 적습니다. value 는 YYYY-MM-DD 날짜이고, null 이면 기한을 비웁니다."""

    model_config = STRICT
    value: StrictStr | None


class TaskChangeOutput(BaseModel):
    """기존 할 일 하나의 담당·기한 변경입니다. 바꾸지 않는 칸은 null 입니다. 완료·취소는 relations 로 냅니다."""

    model_config = STRICT
    source: ProposalLabel = Field(description=_SOURCE)
    target: StrictInt = Field(description="바꿀 할 일의 project_items number")
    assignee: AssigneeChangeOutput | None
    due: DueChangeOutput | None
    reason: StrictStr
    citations: list[StrictInt] = Field(description="판단에 쓴 utterances 번호")

    def to_draft(self) -> TaskChangeDraftDto:
        assignee = self.assignee
        return TaskChangeDraftDto(
            self.source,
            self.target,
            None
            if assignee is None
            else FieldChangeDto(None if assignee.value is None else assignee.value.to_draft()),
            None if self.due is None else FieldChangeDto(self.due.value),
            self.reason,
            tuple(self.citations),
        )


class _ProjectRelationsBase(ItemListOutput):
    """이번 회의 명제와 프로젝트 항목의 관계(종류별 칸), 기존 할 일의 변경 제안입니다."""

    model_config = STRICT
    task_changes: list[TaskChangeOutput]

    def to_drafts(self) -> ProjectRelationDraftsDto:
        relations = tuple(
            link.to_draft(kind)
            for kind in ProjectRelationKind
            for link in getattr(self, _field_of(kind))
        )
        return ProjectRelationDraftsDto(
            relations,
            tuple(item.to_draft() for item in self.task_changes),
            len(self.rejected_fields()),
        )


def _field_of(kind: ProjectRelationKind) -> str:
    return kind.value.lower()


def _relation_field(kind: ProjectRelationKind) -> tuple[Any, Any]:
    return list.__class_getitem__(_link_output(kind)), Field(
        description=f"{kind.definition.label} 관계"
    )


_RELATION_FIELDS: dict[str, Any] = {
    _field_of(kind): _relation_field(kind) for kind in ProjectRelationKind
}

ProjectRelationOutput = create_model(
    "ProjectRelationOutput", __base__=_ProjectRelationsBase, **_RELATION_FIELDS
)
