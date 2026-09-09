from heymoa.application.dto.meeting_analysis.input import MeetingInput
from heymoa.application.dto.meeting_analysis.review import ReviewItem, ReviewReference
from heymoa.application.dto.project_analysis.comparison import (
    ApprovedUpdate,
    ProjectComparison,
    ProjectRelation,
    ReviewSupport,
    TextChange,
)
from heymoa.application.dto.project_analysis.input import (
    ApprovedItem,
    ApprovedReference,
    ProjectInput,
    ProjectSnapshot,
    TaskStatus,
)
from heymoa.application.dto.project_analysis.links import CrossProjectLinks, ProjectBasis
from heymoa.application.dto.project_analysis.summary import (
    ApprovedSource,
    DescriptionSource,
    ProjectSummary,
)
from heymoa.application.identifiers.ordinals import OrdinalTable
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.meeting_relation import RelationJudgment
from heymoa.domain.value_objects.project_relation import ProjectRelationKind
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = [
    "resolve_approved",
    "resolve_review",
    "resolve_project_evidence",
    "validate_cross_project_links",
    "validate_project_comparison",
    "validate_project_summary",
]


def resolve_approved(project: ProjectSnapshot, number: int, revision: int) -> ApprovedReference:
    reference = project.item_numbers().require_item(number, "승인항목")
    if reference.revision != revision:
        raise ValueError("승인항목 revision이 모델 입력과 다릅니다")
    return reference


def resolve_review(inputs: ProjectInput, number: int, revision: int) -> ReviewReference:
    reference = OrdinalTable(_reviews(inputs)).require_item(number, "검토항목")
    if reference.revision != revision:
        raise ValueError("검토항목 revision이 모델 입력과 다릅니다")
    return reference


def resolve_project_evidence(
    project: ProjectSnapshot, numbers: tuple[int, ...]
) -> tuple[Tsid, ...]:
    table = project.evidence_numbers()
    return tuple(table.require_item(number, "승인 근거") for number in numbers)


def validate_project_comparison(
    inputs: ProjectInput, result: ProjectComparison
) -> ProjectComparison:
    reviews = _reviews(inputs)
    approved = {item.reference: item for item in inputs.project.current_items}
    if inputs.meeting is None:
        raise ValueError("프로젝트 비교에 회의 입력이 없습니다")
    citations = {item.id for item in inputs.meeting.utterances}
    for relation in result.relations:
        _require_relation(relation, reviews, approved, citations)
        _require_effect(relation, result)
    for update in result.updates:
        target = approved.get(update.target)
        if target is None:
            raise ValueError("변경 대상이 현재 승인본에 없습니다")
        _require_support(update.support, reviews, citations)
        if update.task_status is not None and target.kind is not ProposalKind.ACTION_ITEM:
            raise ValueError("업무가 아닌 항목의 업무 상태를 바꿀 수 없습니다")
        _require_text(inputs, update.support, update.assignee, update.due)
    for addition in result.additions:
        _require_support((addition.source,), reviews, citations)
        _require_text(inputs, (addition.source,), addition.assignee, addition.due)
    _require_coverage(result, reviews)
    return result


def validate_project_summary(project: ProjectSnapshot, result: ProjectSummary) -> ProjectSummary:
    approved = {item.reference: item for item in project.current_items}
    for statement in result.statements:
        for source in statement.sources:
            if isinstance(source, DescriptionSource):
                if (
                    source.revision != project.description_revision
                    or not (project.description or "").strip()
                ):
                    raise ValueError("요약의 원본 설명·revision이 입력에 없습니다")
            elif isinstance(source, ApprovedSource):
                item = approved.get(source.item)
                if item is None or not set(source.evidence) <= set(item.evidence):
                    raise ValueError("요약의 승인항목·근거가 현재 입력에 없습니다")
    return result


def validate_cross_project_links(
    inputs: ProjectInput, result: CrossProjectLinks
) -> CrossProjectLinks:
    """연결과 제안의 근거가 입력의 프로젝트와 현재 승인본에 있는지 봅니다. 없는 것은 결과째 거절합니다."""
    for link in result.links:
        _require_basis(inputs, link.source)
        _require_basis(inputs, link.target)
    for proposal in result.proposals:
        for basis in proposal.basis:
            _require_basis(inputs, basis)
    return result


def _require_basis(inputs: ProjectInput, basis: ProjectBasis) -> None:
    current = {item.reference for item in inputs.snapshot_of(basis.project_id).current_items}
    if not set(basis.items) <= current:
        raise ValueError("프로젝트 근거의 승인항목·revision 이 현재 승인본에 없습니다")


def _reviews(inputs: ProjectInput) -> dict[ReviewReference, ReviewItem]:
    if inputs.meeting is None or inputs.meeting.review is None:
        raise ValueError("프로젝트 비교에는 현재 검토본이 필요합니다")
    return {item.reference: item for item in inputs.meeting.review.items if item.included}


def _require_coverage(
    result: ProjectComparison, reviews: dict[ReviewReference, ReviewItem]
) -> None:
    unresolved = {item.item for item in result.unresolved}
    addressed = {item.source for item in result.relations}
    addressed.update(item.source.item for item in result.additions)
    addressed.update(source.item for item in result.updates for source in item.support)
    if len(unresolved) != len(result.unresolved) or not unresolved <= reviews.keys():
        raise ValueError("판정 불가의 검토 참조가 중복되거나 현재 입력에 없습니다")
    if addressed | unresolved != reviews.keys():
        raise ValueError("비교에서 빠진 검토 항목은 판정 불가로 명시해야 합니다")


def _require_relation(
    relation: ProjectRelation,
    reviews: dict[ReviewReference, ReviewItem],
    approved: dict[ApprovedReference, ApprovedItem],
    citations: set[Tsid],
) -> None:
    source, target = reviews.get(relation.source), approved.get(relation.target)
    if source is None or target is None:
        raise ValueError("관계 끝점·revision이 현재 검토본·승인본에 없습니다")
    if not relation.kind.accepts(source.kind, target.kind):
        raise ValueError("프로젝트 관계 방향과 항목 종류가 맞지 않습니다")
    if not set(relation.citations) <= citations or not set(relation.approved_evidence) <= set(
        target.evidence
    ):
        raise ValueError("프로젝트 관계의 양쪽 근거가 입력에 없습니다")


def _require_support(
    support: tuple[ReviewSupport, ...],
    reviews: dict[ReviewReference, ReviewItem],
    citations: set[Tsid],
) -> None:
    for source in support:
        if source.item not in reviews or not set(source.citations) <= citations:
            raise ValueError("승인 효과의 검토항목·전사 근거가 입력에 없습니다")


def _require_text(
    inputs: ProjectInput,
    support: tuple[ReviewSupport, ...],
    assignee: TextChange | None,
    due: TextChange | None,
) -> None:
    if inputs.meeting is None:
        raise ValueError("담당·기한 변경에 필요한 회의 근거가 없습니다")
    texts = _supporting_texts(inputs.meeting, support)
    names = [item.name for item in inputs.meeting.speakers if item.name]
    if assignee is not None and assignee.value is not None:
        if not any(assignee.value in text for text in (*texts, *names)):
            raise ValueError("담당 표현이 입력의 실제 발화·화자 이름에 없습니다")
    if due is not None and due.value is not None:
        if not any(due.value in text for text in texts):
            raise ValueError("기한 표현이 근거 발화의 원문에 없습니다")


def _supporting_texts(meeting: MeetingInput, support: tuple[ReviewSupport, ...]) -> tuple[str, ...]:
    """발화 경계를 보존해 서로 다른 근거를 합쳐 새 표현을 만들지 않습니다."""
    ids = {citation for source in support for citation in source.citations}
    return tuple(item.text for item in meeting.utterances if item.id in ids)


def _require_effect(relation: ProjectRelation, result: ProjectComparison) -> None:
    if relation.judgment is RelationJudgment.UNCERTAIN:
        return
    update = next((item for item in result.updates if item.target == relation.target), None)
    kind = relation.kind
    if kind not in (ProjectRelationKind.COEXISTS, ProjectRelationKind.CONFLICTS_WITH):
        if update is None or relation.source not in {source.item for source in update.support}:
            raise ValueError("관계 설명과 승인 효과의 검토 출처가 다릅니다")
    if kind is ProjectRelationKind.REPLACES:
        if (
            update is None
            or update.current is not False
            or not any(item.source.item == relation.source for item in result.additions)
        ):
            raise ValueError("대체에는 이전 유효성 해제와 새 승인 의도가 필요합니다")
    elif kind is ProjectRelationKind.COEXISTS:
        if update is not None and update.current is False:
            raise ValueError("공존 제안으로 이전 항목의 유효성을 해제할 수 없습니다")
    elif kind is ProjectRelationKind.MENTIONS:
        if update is None or not update.evidence_only:
            raise ValueError("재언급은 기존 항목의 근거 추가만 제안해야 합니다")
    elif kind in (ProjectRelationKind.COMPLETES, ProjectRelationKind.CANCELS):
        expected = (
            TaskStatus.COMPLETED if kind is ProjectRelationKind.COMPLETES else TaskStatus.CANCELLED
        )
        if update is None or update.task_status is not expected:
            raise ValueError("완료·취소 설명과 명시적인 업무 상태 변경이 다릅니다")
    elif kind is ProjectRelationKind.REFINES:
        _require_refinement(update)


def _require_refinement(update: ApprovedUpdate | None) -> None:
    if update is None or all(
        value is None for value in (update.content, update.assignee, update.due)
    ):
        raise ValueError("보강에는 내용·담당·기한의 명시적 변경이 필요합니다")
