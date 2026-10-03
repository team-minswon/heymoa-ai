"""회의 뒤 평가 영역에 고정 루브릭을 적용하고, 한 판의 관측 값을 만듭니다."""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, replace

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.result import EvaluationAxis, EvaluationResultDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.meeting_analysis import EvaluationRubric
from heymoa.application.services.meeting_analysis.references import DroppedObservation
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["EvaluationReport", "EvaluationRoute", "apply_rubric", "build_evaluation_report"]

_KIND_NAMES = {
    ProposalKind.AGENDA: "안건",
    ProposalKind.DECISION: "결정",
    ProposalKind.ACTION_ITEM: "할 일",
    ProposalKind.ISSUE: "이슈",
    ProposalKind.QUESTION: "질문",
    ProposalKind.STATUS_REPORT: "현황 보고",
    ProposalKind.INSIGHT: "인사이트",
}
"""평가 범위 문장에 쓰는 명제 종류 이름입니다. 사용자에게 보입니다."""


@dataclass(frozen=True, slots=True)
class EvaluationReport:
    """평가 한 판의 관측 값입니다. 회의 본문과 모델이 쓴 글은 담지 않습니다."""

    prompt: str
    rubric: str | None
    """고정 루브릭의 버전입니다. 루브릭을 끄면 `None` 입니다."""
    observations: tuple[tuple[EvaluationAxis, int], ...]
    """축마다 남은 관찰 수입니다. 관찰이 없는 축도 0 으로 있습니다."""
    dropped: tuple[DroppedObservation, ...]
    unavailable: bool


@dataclass(frozen=True, slots=True)
class EvaluationRoute:
    """평가 영역의 기준과 관측입니다."""

    prompt: str
    rubric: EvaluationRubric | None
    """있으면 scope·criteria 를 코드가 채웁니다. 없으면 모델이 쓴 값을 그대로 둡니다."""
    report: Callable[[Tsid, EvaluationReport], None]


def apply_rubric(
    inputs: MeetingInputDto, result: EvaluationResultDto, rubric: EvaluationRubric
) -> EvaluationResultDto:
    """평가 범위와 기준을 모델 서술 대신 입력 수와 루브릭 버전으로 씁니다. 회의마다 같은 기준을 보이게 합니다."""
    return replace(result, scope=_scope(inputs), criteria=_criteria(rubric))


def build_evaluation_report(
    route: EvaluationRoute,
    result: EvaluationResultDto | None,
    dropped: tuple[DroppedObservation, ...],
) -> EvaluationReport:
    """`result` 가 없으면 평가 결과가 서지 않은 판입니다. 남은 관찰은 0 이고 평가 불가도 아닙니다."""
    counts = Counter(() if result is None else (item.axis for item in result.observations))
    return EvaluationReport(
        route.prompt,
        None if route.rubric is None else route.rubric.version,
        tuple((axis, counts[axis]) for axis in EvaluationAxis),
        dropped,
        result is not None and result.unavailable_reason is not None,
    )


def _scope(inputs: MeetingInputDto) -> str:
    counts = Counter(item.kind for item in inputs.proposals)
    kinds = "·".join(f"{_KIND_NAMES[kind]} {counts[kind]}" for kind in ProposalKind if counts[kind])
    proposals = f"명제 {len(inputs.proposals)}개" + (f"({kinds})" if kinds else "")
    return f"{proposals}, 발화 {len(inputs.utterances)}개"


def _criteria(rubric: EvaluationRubric) -> str:
    return f"루브릭 {rubric.version} — 축 셋, 고칠 것·확인할 것만 관찰"
