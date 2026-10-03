"""회의 → 프로젝트 관계 기록 줄을 관계 타당성 판정(과제 4)의 입력으로 풉니다.

근거는 회의 전사이고(`benchmarks.meeting.claims.MeetingTranscript`), 도착은 케이스가 고정한 승인 항목입니다. 승인 항목의
근거는 이번 회의 발화가 아니라 번호가 없습니다. 판정자에게 보내기 전에 규칙 층의 허용 방향·인용 범위로 거릅니다.
"""

from typing import Any

from benchmarks.experiment.recording import Row
from benchmarks.grading.claims.model_io.inputs import (
    Proposition,
    RelationFamily,
    RelationInput,
    RelationUnit,
)
from benchmarks.grading.subjects import PROPOSAL_KIND_LABELS
from benchmarks.meeting.claims import REFERENCE_POINT, MeetingTranscript
from benchmarks.project.cases import RelationCase
from benchmarks.project.relation_checks import relation_rejections
from heymoa.application.dto.project_analysis.input import ApprovedItemDto

__all__ = ["project_relation_units"]


def project_relation_units(row: Row, case: RelationCase) -> tuple[RelationUnit, ...]:
    """관계마다 하나입니다. 단위 이름은 등급 판정 단위와 같은 `relation-<순번>`(0 부터)입니다."""
    transcript = MeetingTranscript.of(case.inputs.meeting)
    targets = {str(item.reference.id): item for item in case.inputs.targets}
    relations: list[dict[str, Any]] = row.get("relations", [])
    rejections = relation_rejections(row, case)
    return tuple(
        _unit(f"relation-{index}", relation, transcript, targets, rejected)
        for index, (relation, rejected) in enumerate(zip(relations, rejections, strict=True))
    )


def _unit(
    unit_id: str,
    relation: dict[str, Any],
    transcript: MeetingTranscript,
    targets: dict[str, ApprovedItemDto],
    rejected: tuple[str, ...],
) -> RelationUnit:
    source = transcript.proposition(relation["source"]["id"])
    target = targets.get(relation["target"]["id"])
    if source is None or target is None:
        return RelationUnit(unit_id, None)
    subject = RelationInput(
        family=RelationFamily.PROJECT,
        kind=relation["kind"],
        definition_version=int(relation["definition_version"]),
        judgment=relation["judgment"],
        conditions=relation["conditions"],
        reason=relation["reason"],
        citations=transcript.numbers(relation["citations"]),
        source=source,
        target=_approved(target),
        scope=transcript.scope,
        reference_point=REFERENCE_POINT,
        evidence=transcript.evidence,
    )
    return RelationUnit(unit_id, subject, rejected)


def _approved(item: ApprovedItemDto) -> Proposition:
    status = "현재 승인 항목" if item.current else "현재가 아닌 승인 항목"
    if item.task_status is not None:
        status += f", 할 일 상태 {item.task_status.value}"
    return Proposition(PROPOSAL_KIND_LABELS[item.kind], item.content, status, ())
