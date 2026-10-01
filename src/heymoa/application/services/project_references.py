from heymoa.application.dto.project_analysis.input import ApprovedReference, ProjectSnapshot
from heymoa.application.dto.project_analysis.summary import (
    ApprovedSource,
    DescriptionSource,
)
from heymoa.application.identifiers.tsid import Tsid

__all__ = [
    "resolve_approved",
    "resolve_approved_citation",
    "resolve_description_citation",
    "resolve_project_evidence",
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


def resolve_approved_citation(
    project: ProjectSnapshot, number: int, revision: int, evidence: tuple[int, ...]
) -> ApprovedSource | None:
    """모델이 적은 승인항목 인용 하나를 출처로 되돌립니다.

    Returns:
        근거가 0개인 항목이면 None 입니다. 입력은 빈 근거를 허용하는데 출처는 근거를 하나 이상
        요구해서, 모델은 그 항목을 인용할 때 남의 근거 번호를 빌려 옵니다.

    Raises:
        ValueError: 번호·revision·근거 번호가 모델 입력에 없거나, 근거가 그 항목의 것이 아닙니다.
            부르는 쪽이 그 인용만 버립니다.
    """
    reference = resolve_approved(project, number, revision)
    item = next(item for item in project.current_items if item.reference == reference)
    if not item.evidence:
        return None
    # **중복은 접는다.** 같은 근거를 두 번 적은 것은 정보 손실이 아닌데, 거절하면 만들어진
    # 요약을 통째로 버려 사용자가 아무것도 못 본다. 순서는 모델이 적은 그대로 둔다 (APP-683)
    cited = tuple(dict.fromkeys(resolve_project_evidence(project, evidence)))
    if not set(cited) <= set(item.evidence):
        raise ValueError("승인 근거가 인용한 승인항목의 것이 아닙니다")
    return ApprovedSource(reference, cited)


def resolve_description_citation(project: ProjectSnapshot, revision: int) -> DescriptionSource:
    """원본 설명 인용 하나를 출처로 되돌립니다. 입력과 어긋나면 `ValueError` 입니다."""
    if revision != project.description_revision or not (project.description or "").strip():
        raise ValueError("요약의 원본 설명·revision이 입력에 없습니다")
    return DescriptionSource(revision)
