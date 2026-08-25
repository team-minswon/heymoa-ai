from tests.evaluation.live_context._quality.models import (
    PhenomenonReport,
    QualityGateError,
    QualityReport,
    SliceReport,
)
from tests.evaluation.live_context.cases import PHENOMENA, AnnotationProtocol
from tests.evaluation.live_context.matching import SampleStatus, Score

MIN_MEETING_SESSIONS = 10
MIN_PHENOMENON_POSITIVES = 30
MIN_PHENOMENON_MEETING_TYPES = 3


def require_quality(report: QualityReport) -> None:
    if report.failures:
        raise QualityGateError("; ".join(report.failures))


def failures(
    protocol: AnnotationProtocol,
    supported_recall: Score,
    resolution_recall: Score,
    false_closures: int,
    forbidden_violations: int,
    kinds: dict[str, SliceReport],
    meetings: dict[str, SliceReport],
    phenomena: dict[str, PhenomenonReport],
) -> tuple[str, ...]:
    found: list[str] = []
    _minimum(found, "supported recall", supported_recall, 0.75)
    _minimum(found, "answerable Question resolution recall", resolution_recall, 0.75)
    if false_closures:
        found.append(f"false Question closure={false_closures}")
    if forbidden_violations:
        found.append(f"forbidden operation={forbidden_violations}")
    if protocol.durability_alpha < 0.80:
        found.append("durability alpha<0.80")
    if protocol.target_relation_alpha < 0.75:
        found.append("target/relation alpha<0.75")
    if protocol.outcome_alpha < 0.75:
        found.append("outcome alpha<0.75")
    for phenomenon in PHENOMENA:
        report = phenomena[phenomenon]
        if protocol.phenomenon_alpha[phenomenon] < 0.70:
            found.append(f"{phenomenon} alpha<0.70")
        if (
            protocol.phenomenon_positives[phenomenon] < MIN_PHENOMENON_POSITIVES
            or protocol.phenomenon_meeting_types[phenomenon] < MIN_PHENOMENON_MEETING_TYPES
        ):
            found.append(f"{phenomenon} phenomenon sample=INSUFFICIENT_SAMPLE")
        _maximum(
            found,
            f"{phenomenon} wrong-kind absorption",
            report.wrong_kind_absorption,
            0.02,
        )
    for kind, kind_report in kinds.items():
        if kind_report.samples < protocol.kind_minimums[kind]:
            found.append(f"{kind} kind sample=INSUFFICIENT_SAMPLE")
        _minimum(found, f"{kind} precision", kind_report.precision, 0.90)
        _minimum(found, f"{kind} recall", kind_report.recall, 0.60)
    for meeting_type, meeting_report in meetings.items():
        global_sessions = protocol.meeting_type_sessions[meeting_type]
        if global_sessions < MIN_MEETING_SESSIONS:
            found.append(f"{meeting_type} meeting coverage={global_sessions}")
        if meeting_report.samples < protocol.meeting_type_minimums[meeting_type]:
            found.append(f"{meeting_type} sample=INSUFFICIENT_SAMPLE")
        _minimum(found, f"{meeting_type} recall", meeting_report.recall, 0.60)
    return tuple(found)


def _minimum(found: list[str], name: str, value: Score, floor: float) -> None:
    if value is SampleStatus.INSUFFICIENT_SAMPLE:
        found.append(f"{name}=INSUFFICIENT_SAMPLE")
    elif value < floor:
        found.append(f"{name}={value:.4f}<{floor:.2f}")


def _maximum(found: list[str], name: str, value: Score, ceiling: float) -> None:
    if value is SampleStatus.INSUFFICIENT_SAMPLE:
        found.append(f"{name}=INSUFFICIENT_SAMPLE")
    elif value > ceiling:
        found.append(f"{name}={value:.4f}>{ceiling:.2f}")
