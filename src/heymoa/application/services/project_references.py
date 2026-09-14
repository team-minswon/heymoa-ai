from heymoa.application.dto.project_analysis.input import ApprovedReference, ProjectSnapshot
from heymoa.application.dto.project_analysis.summary import (
    ApprovedSource,
    DescriptionSource,
    ProjectSummary,
)
from heymoa.application.identifiers.tsid import Tsid

__all__ = [
    "resolve_approved",
    "resolve_project_evidence",
    "validate_project_summary",
]


def resolve_approved(project: ProjectSnapshot, number: int, revision: int) -> ApprovedReference:
    reference = project.item_numbers().require_item(number, "승인항목")
    if reference.revision != revision:
        raise ValueError("승인항목 revision이 모델 입력과 다릅니다")
    return reference


def resolve_project_evidence(
    project: ProjectSnapshot, numbers: tuple[int, ...]
) -> tuple[Tsid, ...]:
    table = project.evidence_numbers()
    return tuple(table.require_item(number, "승인 근거") for number in numbers)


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
