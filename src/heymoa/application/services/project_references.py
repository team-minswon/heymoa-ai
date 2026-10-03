from dataclasses import dataclass

from heymoa.application.dto.project_analysis.input import ApprovedReferenceDto, ProjectSnapshotDto
from heymoa.application.dto.project_analysis.summary import (
    ApprovedCitationDraftDto,
    ApprovedSourceDto,
    DescriptionCitationDraftDto,
    DescriptionSourceDto,
    ProjectSummaryDraftDto,
    ProjectSummaryDto,
    SummaryStatementDto,
)
from heymoa.application.identifiers.tsid import Tsid

__all__ = [
    "SummaryReading",
    "resolve_approved",
    "resolve_approved_citation",
    "resolve_description_citation",
    "resolve_project_evidence",
    "to_summary_reading",
]


class _UnsupportedCitationError(ValueError):
    """인용한 근거가 입력에는 있지만 그 승인항목을 받치지 않습니다."""


def resolve_approved(
    project: ProjectSnapshotDto, number: int, revision: int
) -> ApprovedReferenceDto:
    reference = project.item_numbers().require_item(number, "승인항목")
    if reference.revision != revision:
        raise ValueError("승인항목 revision이 모델 입력과 다릅니다")
    return reference


def resolve_project_evidence(
    project: ProjectSnapshotDto, numbers: tuple[int, ...]
) -> tuple[Tsid, ...]:
    table = project.evidence_numbers()
    return tuple(table.require_item(number, "승인 근거") for number in numbers)


def resolve_approved_citation(
    project: ProjectSnapshotDto, number: int, revision: int, evidence: tuple[int, ...]
) -> ApprovedSourceDto | None:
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
        raise _UnsupportedCitationError("승인 근거가 인용한 승인항목의 것이 아닙니다")
    return ApprovedSourceDto(reference, cited)


def resolve_description_citation(
    project: ProjectSnapshotDto, revision: int
) -> DescriptionSourceDto:
    """원본 설명 인용 하나를 출처로 되돌립니다. 입력과 어긋나면 `ValueError` 입니다."""
    if revision != project.description_revision or not (project.description or "").strip():
        raise ValueError("요약의 원본 설명·revision이 입력에 없습니다")
    return DescriptionSourceDto(revision)


@dataclass(frozen=True, slots=True)
class SummaryReading:
    result: ProjectSummaryDto
    dropped: tuple[str, ...]
    """버린 인용마다 사유 하나입니다. 사유는 고정 문자열이라 모델이 쓴 글이 안 실립니다."""
    unsupported: int
    """버린 인용 중 그 승인항목을 받치지 않는 것(근거 없는 항목, 남의 근거)의 수입니다.
    나머지는 입력에 없는 번호·revision 을 적은 것입니다."""


_UNCITABLE = "근거 없는 승인항목을 인용했습니다"


def to_summary_reading(
    project: ProjectSnapshotDto, draft: ProjectSummaryDraftDto
) -> SummaryReading:
    """출처를 하나씩 되돌려 요약으로 바꿉니다. 입력과 어긋난 인용은 그것만 버립니다.

    받쳐 줄 출처가 하나도 안 남은 문장만 버립니다. **남은 문장이 없고 거절한 인용이 있으면**
    첫 거절 사유로 올립니다 — 빈 결과를 성공으로 세지 않습니다.

    Raises:
        ValueError: 남은 문장이 없고 입력과 어긋난 인용이 있었습니다.
    """
    statements = []
    dropped: list[str] = []
    rejected: list[ValueError] = []
    unsupported = 0
    for item in draft.statements:
        sources = []
        for citation in item.sources:
            try:
                source = _to_source(project, citation)
            except ValueError as error:
                rejected.append(error)
                dropped.append(str(error))
                unsupported += isinstance(error, _UnsupportedCitationError)
                continue
            if source is None:
                dropped.append(_UNCITABLE)
                unsupported += 1
            else:
                sources.append(source)
        if sources:
            statements.append(
                SummaryStatementDto(item.section, item.title, item.explanation, tuple(sources))
            )
    if rejected and not statements:
        raise rejected[0]
    result = ProjectSummaryDto(
        tuple(statements),
        draft.criteria,
        # **문장이 있으면 사유는 버린다.** 모델은 설명 없는 프로젝트에서 사유 칸에 「목적은 확정
        # 못 한다」 같은 단서를 적는다. 문장은 출처 검증을 따로 받는다
        None if statements else draft.unavailable_reason,
    )
    return SummaryReading(result, tuple(dropped), unsupported)


def _to_source(
    project: ProjectSnapshotDto, citation: DescriptionCitationDraftDto | ApprovedCitationDraftDto
) -> DescriptionSourceDto | ApprovedSourceDto | None:
    if isinstance(citation, DescriptionCitationDraftDto):
        return resolve_description_citation(project, citation.revision)
    return resolve_approved_citation(project, citation.number, citation.revision, citation.evidence)
