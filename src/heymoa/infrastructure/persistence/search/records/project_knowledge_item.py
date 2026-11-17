"""프로젝트 지식 색인 행과 승인 항목 사이의 변환입니다."""

from datetime import date
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import BigInteger, Date, String, Text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from heymoa.application.dto.assignee import (
    PersonAssigneeDto,
    ProjectAssignee,
    SpeakerLabelAssigneeDto,
)
from heymoa.application.dto.meeting_analysis.input import ParticipantKind
from heymoa.application.dto.project_analysis.input import ApprovedItemDto, ApprovedReferenceDto
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.task import TaskStatus
from heymoa.infrastructure.persistence.database.columns import Base
from heymoa.infrastructure.persistence.search.embeddings import DIMENSIONS

__all__ = [
    "ProjectKnowledgeItemRecord",
    "ProjectKnowledgeVersionRecord",
    "to_approved_item",
    "to_index_row",
]

_SPEAKER_LABEL = "SPEAKER_LABEL"


class ProjectKnowledgeItemRecord(Base):
    """승인 항목 하나와 그 벡터입니다."""

    __tablename__ = "project_knowledge_index"

    project_id: Mapped[str] = mapped_column(String(13), primary_key=True)
    item_id: Mapped[str] = mapped_column(String(13), primary_key=True)
    revision: Mapped[int] = mapped_column(BigInteger)
    kind: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    task_status: Mapped[str | None] = mapped_column(String(16))
    assignee_type: Mapped[str | None] = mapped_column(String(16))
    assignee_ref: Mapped[str | None] = mapped_column(String(13))
    assignee_name: Mapped[str | None] = mapped_column(Text)
    due: Mapped[date | None] = mapped_column(Date)
    evidence: Mapped[list[str]] = mapped_column(ARRAY(Text))
    embedding: Mapped[list[float] | None] = mapped_column(Vector(DIMENSIONS))
    embedding_model: Mapped[str | None] = mapped_column(Text)


class ProjectKnowledgeVersionRecord(Base):
    """색인이 따라잡은 승인 버전과, 쓰기 시작한 가장 새 승인 버전입니다."""

    __tablename__ = "project_knowledge_versions"

    project_id: Mapped[str] = mapped_column(String(13), primary_key=True)
    approval_version: Mapped[int | None] = mapped_column(BigInteger)
    replacing_version: Mapped[int] = mapped_column(BigInteger)


def to_index_row(project_id: Tsid, item: ApprovedItemDto) -> dict[str, Any]:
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


def to_approved_item(row: Any) -> ApprovedItemDto:
    """행을 승인 항목으로 바꿉니다. 색인에는 현재 항목만 있으므로 모두 현재로 읽습니다."""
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
    return ApprovedItemDto(
        ApprovedReferenceDto(parse_tsid(item_id), int(revision)),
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
    if isinstance(assignee, PersonAssigneeDto):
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
        return SpeakerLabelAssigneeDto(parse_tsid(ref), name)
    return PersonAssigneeDto(ParticipantKind(kind), parse_tsid(ref), name)
