"""프로젝트 지식 색인 행과 승인 항목 사이의 변환입니다."""

from typing import Any

from heymoa.application.dto.assignee import PersonAssignee, ProjectAssignee, SpeakerLabelAssignee
from heymoa.application.dto.meeting_analysis.input import ParticipantKind
from heymoa.application.dto.project_analysis.input import ApprovedItem, ApprovedReference
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.task import TaskStatus

__all__ = ["to_approved_item", "to_index_row"]

_SPEAKER_LABEL = "SPEAKER_LABEL"


def to_index_row(project_id: Tsid, item: ApprovedItem) -> dict[str, Any]:
    return {
        "project_id": str(project_id),
        "item_id": str(item.reference.id),
        "revision": item.reference.revision,
        "kind": item.kind.value,
        "content": item.content,
        "task_status": None if item.task_status is None else item.task_status.value,
        **_assignee_columns(item.assignee),
        "due": item.due,
        "evidence": [str(evidence) for evidence in item.evidence],
    }


def to_approved_item(row: Any) -> ApprovedItem:
    """색인에는 현재 항목만 두므로 읽은 항목은 모두 현재입니다."""
    (
        item_id,
        revision,
        kind,
        content,
        task_status,
        assignee_type,
        assignee_ref,
        assignee_name,
        due,
        evidence,
    ) = row
    return ApprovedItem(
        ApprovedReference(parse_tsid(item_id), int(revision)),
        ProposalKind(kind),
        content,
        True,
        None if task_status is None else TaskStatus(task_status),
        _assignee(assignee_type, assignee_ref, assignee_name),
        due,
        tuple(parse_tsid(value) for value in evidence),
    )


def _assignee_columns(assignee: ProjectAssignee | None) -> dict[str, str | None]:
    """담당 하나를 종류·참조 id·이름(라벨) 세 칸으로 펼칩니다."""
    if assignee is None:
        return {"assignee_type": None, "assignee_ref": None, "assignee_name": None}
    if isinstance(assignee, PersonAssignee):
        return {
            "assignee_type": assignee.kind.value,
            "assignee_ref": str(assignee.id),
            "assignee_name": assignee.name,
        }
    return {
        "assignee_type": _SPEAKER_LABEL,
        "assignee_ref": str(assignee.note_id),
        "assignee_name": assignee.label,
    }


def _assignee(kind: str | None, ref: str | None, name: str | None) -> ProjectAssignee | None:
    if kind is None or ref is None or name is None:
        return None
    if kind == _SPEAKER_LABEL:
        return SpeakerLabelAssignee(parse_tsid(ref), name)
    return PersonAssignee(ParticipantKind(kind), parse_tsid(ref), name)
