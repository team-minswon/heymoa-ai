"""프로젝트 대비 판정의 모델 초안 선별입니다. 끝낼 표시와 할 일 상태는 여기서 관계 종류 정의로 붙습니다.

판정 하나마다 받을 값과 버리거나 줄인 사유를 함께 돌려줍니다. 규칙 위반은 사유로 판정하고, 라벨·번호를
되돌리지 못한 것만 예외로 받아 사유로 옮깁니다. 선별 결과 값과 되돌리는 표는 이 선별만 써서 함께 둡니다.
"""

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

from heymoa.application.dto.assignee import MeetingAssignee
from heymoa.application.dto.meeting_analysis.input import (
    MeetingInputDto,
    MeetingProposalDto,
    ProposalReferenceDto,
)
from heymoa.application.dto.meeting_analysis.project_relation import (
    FieldChangeDto,
    MeetingProjectRelationDto,
    ProjectRelationDraftDto,
    ProjectRelationDraftsDto,
    ProjectRelationInputDto,
    TaskChangeDraftDto,
    TaskChangeDto,
)
from heymoa.application.dto.project_analysis.input import ApprovedItemDto, ApprovedReferenceDto
from heymoa.application.identifiers.ordinals import OrdinalTable
from heymoa.application.services.meeting_analysis.references import (
    REJECTED_BY_SCHEMA,
    resolve_citations,
    resolve_label,
)
from heymoa.application.services.meeting_analysis.relations.assignments import resolve_assignee
from heymoa.domain.value_objects.project_relation import SOURCE_KINDS, ProjectRelationKind
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["ProjectRelationScreening", "screen_project_relations"]

type _Pair = tuple[ProposalReferenceDto, ApprovedReferenceDto]
type _Judged[T] = tuple[T | None, tuple[str, ...]]
"""받을 값(없으면 버림)과 버리거나 줄인 사유입니다."""


@dataclass(frozen=True, slots=True)
class DroppedProjectJudgment:
    """모델이 낸 프로젝트 관계·할 일 변경 중 규칙에 맞지 않아 버리거나 줄인 부분입니다."""

    kind: ProjectRelationKind | None
    """할 일 변경을 버리거나 줄였거나, 스키마를 어겨 종류를 읽지 못했으면 `None` 입니다."""
    reason: str


@dataclass(frozen=True, slots=True)
class ProjectRelationScreening:
    relations: tuple[MeetingProjectRelationDto, ...]
    task_changes: tuple[TaskChangeDto, ...]
    dropped: tuple[DroppedProjectJudgment, ...]

    def count_drops(self) -> dict[str, int]:
        """버리거나 줄인 판정의 사유별 수입니다."""
        return dict(Counter(item.reason for item in self.dropped))


def screen_project_relations(
    inputs: ProjectRelationInputDto, drafts: ProjectRelationDraftsDto
) -> ProjectRelationScreening:
    """라벨·번호 그대로의 초안을 참조로 해석하고, 판정 하나 단위로 받거나 버립니다.

    도착은 이번 입력의 도착 항목 표 안이어야 합니다. 철회한 명제를 출발로 쓰거나 종류 정의가 허용하지
    않는 방향이면 그 관계만 버립니다. 완료·취소 관계에는 도착 할 일의 상태 변경 제안을 코드가 붙입니다 —
    모델이 같은 출발·도착의 변경을 냈으면 거기에 싣고, 없으면 관계의 이유·근거로 새로 둡니다. 같은
    출발·도착에 완료와 취소가 함께 오면 뒤의 것을 버립니다. 판정 하나 때문에 영역을 버리지 않습니다(APP-579).
    """
    lookup = _Lookup.of(inputs)
    relations, relation_drops = _screen_relations(lookup, drafts.relations)
    changes, change_drops = _screen_task_changes(lookup, drafts.task_changes, relations)
    rejected = tuple(
        DroppedProjectJudgment(None, REJECTED_BY_SCHEMA) for _ in range(drafts.rejected)
    )
    return ProjectRelationScreening(relations, changes, rejected + relation_drops + change_drops)


@dataclass(frozen=True, slots=True)
class _Lookup:
    """초안의 라벨·번호를 되돌리는 표입니다. 선별 한 번에 한 번 만듭니다."""

    meeting: MeetingInputDto
    current: dict[ProposalReferenceDto, MeetingProposalDto]
    numbers: OrdinalTable[ApprovedReferenceDto]
    targets: dict[ApprovedReferenceDto, ApprovedItemDto]

    @classmethod
    def of(cls, inputs: ProjectRelationInputDto) -> "_Lookup":
        return cls(
            inputs.meeting,
            {item.reference: item for item in inputs.meeting.current_items},
            inputs.target_numbers(),
            {item.reference: item for item in inputs.targets},
        )

    def endpoints(self, source: str, target: int) -> tuple[MeetingProposalDto, ApprovedItemDto]:
        """출발 라벨과 도착 번호를 이번 입력의 명제·프로젝트 항목으로 되돌립니다.

        Raises:
            ValueError: 표 밖 라벨·번호이거나, 철회한 명제나 프로젝트와 견주지 않는 종류를 출발로 썼을 때.
        """
        proposal = self.current.get(resolve_label(self.meeting, source))
        if proposal is None:
            raise ValueError("철회한 명제를 출발로 썼습니다")
        if proposal.kind not in SOURCE_KINDS:
            raise ValueError("프로젝트와 견주지 않는 종류의 명제를 출발로 썼습니다")
        return proposal, self.targets[self.numbers.require_item(target, "프로젝트 항목")]


def _screen_relations(
    lookup: _Lookup, drafts: tuple[ProjectRelationDraftDto, ...]
) -> tuple[tuple[MeetingProjectRelationDto, ...], tuple[DroppedProjectJudgment, ...]]:
    kept: list[MeetingProjectRelationDto] = []
    kinds: dict[_Pair, set[ProjectRelationKind]] = {}
    dropped: list[DroppedProjectJudgment] = []
    for draft in drafts:
        relation, reasons = _judge_relation(lookup, draft, kinds)
        if relation is not None:
            kept.append(relation)
            kinds.setdefault((relation.source, relation.target), set()).add(relation.kind)
        dropped.extend(DroppedProjectJudgment(draft.kind, reason) for reason in reasons)
    return tuple(kept), tuple(dropped)


def _judge_relation(
    lookup: _Lookup,
    draft: ProjectRelationDraftDto,
    kinds: Mapping[_Pair, set[ProjectRelationKind]],
) -> _Judged[MeetingProjectRelationDto]:
    """같은 출발·도착·종류는 먼저 온 관계만, 같은 출발·도착의 완료·취소도 먼저 온 것만 받습니다."""
    try:
        source, target = lookup.endpoints(draft.source, draft.target)
        relation = MeetingProjectRelationDto(
            source.reference,
            target.reference,
            target.kind,
            draft.kind,
            draft.judgment,
            draft.reason,
            draft.conditions if draft.conditions and draft.conditions.strip() else None,
            resolve_citations(lookup.meeting, draft.citations),
        )
    except ValueError as error:
        return None, (str(error),)
    if not draft.kind.accepts(source.kind, target.kind):
        return None, (f"{source.kind}→{target.kind} 는 정의가 허용하지 않는 종류입니다",)
    same_pair = kinds.get((relation.source, relation.target), set())
    if relation.kind in same_pair:
        return None, ("같은 관계가 두 번 왔습니다",)
    if relation.kind.task_status is not None and any(
        other.task_status is not None for other in same_pair
    ):
        return None, ("같은 할 일에 완료와 취소가 함께 왔습니다",)
    return relation, ()


def _screen_task_changes(
    lookup: _Lookup,
    drafts: tuple[TaskChangeDraftDto, ...],
    relations: tuple[MeetingProjectRelationDto, ...],
) -> tuple[tuple[TaskChangeDto, ...], tuple[DroppedProjectJudgment, ...]]:
    closing = {
        (relation.source, relation.target): relation
        for relation in relations
        if relation.kind.task_status is not None
    }
    kept: dict[_Pair, TaskChangeDto] = {}
    dropped: list[DroppedProjectJudgment] = []
    for draft in drafts:
        change, reasons = _judge_task_change(lookup, draft, closing, frozenset(kept))
        if change is not None:
            kept[(change.proposal, change.target)] = change
        dropped.extend(DroppedProjectJudgment(None, reason) for reason in reasons)
    for pair, relation in closing.items():
        kept.setdefault(pair, _status_change(relation))
    return tuple(kept.values()), tuple(dropped)


def _judge_task_change(
    lookup: _Lookup,
    draft: TaskChangeDraftDto,
    closing: Mapping[_Pair, MeetingProjectRelationDto],
    judged: frozenset[_Pair],
) -> _Judged[TaskChangeDto]:
    """할 일이 아닌 도착과 같은 할 일의 두 번째 변경은 버립니다."""
    try:
        source, target = lookup.endpoints(draft.source, draft.target)
    except ValueError as error:
        return None, (str(error),)
    pair = (source.reference, target.reference)
    if target.kind is not ProposalKind.ACTION_ITEM:
        return None, ("할 일이 아닌 항목의 변경 제안입니다",)
    if pair in judged:
        return None, ("같은 할 일 변경이 두 번 왔습니다",)
    return _build_task_change(lookup.meeting, draft, pair, closing.get(pair))


def _build_task_change(
    meeting: MeetingInputDto,
    draft: TaskChangeDraftDto,
    pair: _Pair,
    closing: MeetingProjectRelationDto | None,
) -> _Judged[TaskChangeDto]:
    """완료·취소 관계가 있으면 그 상태를 싣습니다. 요청 밖 담당·날짜 아닌 기한은 그 필드만 뺍니다."""
    assignee, assignee_reason = _assignee_change(meeting, draft)
    due, due_reason = _due_change(draft)
    try:
        change = TaskChangeDto(
            pair[0],
            pair[1],
            closing.kind.task_status if closing is not None else None,
            assignee,
            due,
            draft.reason,
            resolve_citations(meeting, draft.citations),
        )
    except ValueError as error:
        return None, (str(error),)
    return change, tuple(reason for reason in (assignee_reason, due_reason) if reason is not None)


def _status_change(relation: MeetingProjectRelationDto) -> TaskChangeDto:
    """모델이 같은 할 일 변경을 내지 않은 완료·취소 관계의 상태 변경 제안입니다."""
    return TaskChangeDto(
        relation.source,
        relation.target,
        relation.kind.task_status,
        None,
        None,
        relation.reason,
        relation.citations,
    )


def _assignee_change(
    meeting: MeetingInputDto, draft: TaskChangeDraftDto
) -> tuple[FieldChangeDto[MeetingAssignee | None] | None, str | None]:
    """담당 변경 한 칸입니다. 화자 정보가 없는 회의는 새 담당 지정을 빼고 비우기만 받습니다.

    할 일 변경에는 후보 칸이 없어 확정 담당을 후보로 내릴 자리가 없습니다. 발화의 주인을 모르는 회의에서
    틀린 담당이 박히는 것보다 바꾸지 않는 편이 낫습니다(`SpeakerState`).
    """
    if draft.assignee is None:
        return None, None
    if draft.assignee.value is None:
        return FieldChangeDto(None), None
    if not meeting.read.speakers_processed:
        return None, "화자 정보가 없어 담당 지정 변경을 두지 않았습니다"
    try:
        return FieldChangeDto(resolve_assignee(meeting, draft.assignee.value)), None
    except ValueError as error:
        return None, str(error)


def _due_change(draft: TaskChangeDraftDto) -> tuple[FieldChangeDto[date | None] | None, str | None]:
    if draft.due is None:
        return None, None
    if draft.due.value is None:
        return FieldChangeDto(None), None
    try:
        return FieldChangeDto(date.fromisoformat(draft.due.value)), None
    except ValueError:
        return None, "기한은 YYYY-MM-DD 날짜여야 합니다"
