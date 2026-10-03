"""할 일 담당·기한 판정의 발화 창 선택과 모델 초안 선별입니다.

선별 결과 값은 이 선별만 만들어 함께 둡니다.
"""

from dataclasses import dataclass
from datetime import date

from heymoa.application.dto.assignee import (
    MeetingAssignee,
    ParticipantAssigneeDto,
    SpeakerAssigneeDto,
)
from heymoa.application.dto.meeting_analysis.assignment import (
    AssigneeDraftDto,
    AssignmentDraftDto,
    AssignmentDraftsDto,
    AssignmentDto,
    AssignmentInputDto,
    AssignmentWindowDto,
)
from heymoa.application.dto.meeting_analysis.input import (
    MeetingInputDto,
    MeetingProposalDto,
    ProposalReferenceDto,
)
from heymoa.application.identifiers.ordinals import OrdinalTable
from heymoa.application.services.meeting_analysis.references import (
    REJECTED_BY_SCHEMA,
    resolve_citations,
    resolve_slot,
)
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = [
    "AssignmentScreening",
    "participant_table",
    "resolve_assignee",
    "screen_assignments",
    "select_assignment_windows",
]


@dataclass(frozen=True, slots=True)
class DroppedAssignment:
    """모델이 낸 담당·기한 중 규칙에 맞지 않아 버리거나 미정으로 돌린 부분입니다."""

    action_item: int | None
    """스키마를 어겨 할 일 번호를 읽지 못했으면 `None` 입니다."""
    reason: str


@dataclass(frozen=True, slots=True)
class AssignmentScreening:
    assignments: tuple[AssignmentDto, ...]
    """현재 할 일마다 하나씩 입력 순서입니다. 모델이 빠뜨린 할 일은 미정으로 채웁니다."""
    dropped: tuple[DroppedAssignment, ...]


def participant_table(inputs: MeetingInputDto) -> OrdinalTable[ParticipantAssigneeDto]:
    """모델이 보는 참여자 번호표입니다. 렌더와 되돌리기가 같은 표를 봅니다."""
    return OrdinalTable(ParticipantAssigneeDto(item.kind, item.id) for item in inputs.participants)


def select_assignment_windows(inputs: MeetingInputDto, window: int) -> AssignmentInputDto:
    """현재 할 일마다 인용 발화와 그 앞뒤 `window` 개 발화를 고릅니다."""
    utterances = inputs.utterances
    positions = {item.id: position for position, item in enumerate(utterances)}
    windows = []
    for item in _current_action_items(inputs):
        centers = [positions[citation.segment_id] for citation in item.citations]
        selected = sorted(
            {
                position
                for center in centers
                for position in range(max(0, center - window), center + window + 1)
                if position < len(utterances)
            }
        )
        windows.append(
            AssignmentWindowDto(
                item.reference, tuple(utterances[position].id for position in selected)
            )
        )
    return AssignmentInputDto(inputs, tuple(windows))


def screen_assignments(inputs: MeetingInputDto, drafts: AssignmentDraftsDto) -> AssignmentScreening:
    """번호 그대로의 초안을 입력의 참조로 해석하고, 규칙을 어긴 부분만 버리거나 미정으로 돌립니다.

    출력이 할 일 번호를 받으므로 할 일이 아닌 명제의 담당·기한은 출력에 없습니다. 표 밖 번호·철회한
    할 일·같은 할 일의 두 번째 판정은 버리고, 요청 밖 참조나 확정 값과 같이 온 후보는 그 담당 또는
    기한만 미정·후보 없음으로 둡니다. 판정 하나 때문에 영역을 버리지 않습니다(APP-579).
    """
    current = tuple(item.reference for item in _current_action_items(inputs))
    kept: dict[ProposalReferenceDto, AssignmentDto] = {}
    dropped = [DroppedAssignment(None, REJECTED_BY_SCHEMA) for _ in range(drafts.rejected)]
    for draft in drafts.items:
        assignment, reasons = _judge_assignment(inputs, current, tuple(kept), draft)
        dropped.extend(DroppedAssignment(draft.action_item, reason) for reason in reasons)
        if assignment is not None:
            kept[assignment.proposal] = assignment
    return AssignmentScreening(
        tuple(kept.get(reference) or _undetermined(reference) for reference in current),
        tuple(dropped),
    )


def _judge_assignment(
    inputs: MeetingInputDto,
    current: tuple[ProposalReferenceDto, ...],
    judged: tuple[ProposalReferenceDto, ...],
    draft: AssignmentDraftDto,
) -> tuple[AssignmentDto | None, tuple[str, ...]]:
    """초안 하나를 담당·기한 하나로 되돌립니다. 버리거나 미정으로 돌린 부분은 사유로 돌려줍니다."""
    try:
        proposal = resolve_slot(inputs, ProposalKind.ACTION_ITEM, draft.action_item)
        citations = resolve_citations(inputs, draft.citations)
    except ValueError as error:
        return None, (str(error),)
    if proposal not in current:
        return None, ("철회한 할 일에는 담당·기한을 두지 않습니다",)
    if proposal in judged:
        return None, ("같은 할 일의 담당·기한이 두 번 왔습니다",)
    assignee, assignee_candidates, assignee_reason = _assignees(inputs, draft)
    due, due_candidates, due_reason = _dues(draft)
    reasons = tuple(reason for reason in (assignee_reason, due_reason) if reason is not None)
    assignment = AssignmentDto(
        proposal, assignee, assignee_candidates, due, due_candidates, citations
    )
    return assignment, reasons


def _assignees(
    inputs: MeetingInputDto, draft: AssignmentDraftDto
) -> tuple[MeetingAssignee | None, tuple[MeetingAssignee, ...], str | None]:
    """담당과 후보를 되돌립니다. 화자 정보가 없는 회의는 확정 담당을 후보로 내립니다.

    화자 분리가 없거나 실패하면 "제가 할게요"의 주인을 알 수 없어 모델이 아무 참여자에게 붙일 수
    있습니다. 틀린 담당자가 박히는 것이 비는 것보다 나쁘므로 사람이 검토에서 고르게 둡니다(`SpeakerState`).
    """
    if draft.assignee is not None and draft.assignee_candidates:
        return None, (), "확정 담당과 담당 후보가 함께 왔습니다"
    try:
        value = resolve_assignee(inputs, draft.assignee) if draft.assignee is not None else None
        candidates = tuple(
            dict.fromkeys(
                resolve_assignee(inputs, candidate) for candidate in draft.assignee_candidates
            )
        )
    except ValueError as error:
        return None, (), str(error)
    if value is not None and not inputs.read.speakers_processed:
        return None, (value,), "화자 정보가 없어 확정 담당을 후보로 내렸습니다"
    return value, candidates, None


def resolve_assignee(inputs: MeetingInputDto, draft: AssigneeDraftDto) -> MeetingAssignee:
    """담당 번호를 요청의 화자·참여자 참조로 되돌립니다. 프로젝트 대비의 할 일 변경도 같은 표를 봅니다.

    Raises:
        ValueError: 두 칸을 다 채웠거나 다 비웠을 때, 표 밖 번호일 때.
    """
    if (draft.speaker is None) == (draft.participant is None):
        raise ValueError("담당은 화자와 참여자 중 하나만 가리켜야 합니다")
    if draft.speaker is not None:
        return SpeakerAssigneeDto(inputs.speaker_numbers().require_item(draft.speaker, "화자"))
    return participant_table(inputs).require_item(draft.participant, "참여자")


def _dues(draft: AssignmentDraftDto) -> tuple[date | None, tuple[date, ...], str | None]:
    if draft.due is not None and draft.due_candidates:
        return None, (), "확정 기한과 기한 후보가 함께 왔습니다"
    try:
        value = date.fromisoformat(draft.due) if draft.due is not None else None
        candidates = tuple(dict.fromkeys(date.fromisoformat(item) for item in draft.due_candidates))
    except ValueError:
        return None, (), "기한은 YYYY-MM-DD 날짜여야 합니다"
    return value, candidates, None


def _undetermined(proposal: ProposalReferenceDto) -> AssignmentDto:
    return AssignmentDto(proposal, None, (), None, (), ())


def _current_action_items(inputs: MeetingInputDto) -> tuple[MeetingProposalDto, ...]:
    """철회하지 않은 할 일입니다. 담당·기한은 이것들에만 붙습니다."""
    return tuple(item for item in inputs.current_items if item.kind is ProposalKind.ACTION_ITEM)
