"""판정자 층과 규칙 층의 품질 지표입니다. 등급·고칠 곳과 기록의 계약 위반에서 셉니다."""

from pathlib import Path
from typing import Any

from benchmarks.datasets.card import load_card
from benchmarks.datasets.references import load_references
from benchmarks.experiment.definition import Workflow
from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.grading.grades import GradeRecord, RuleCheckRecord
from benchmarks.grading.models.rubric import FixTag, GateAnswer
from benchmarks.grading.rule_checks import Verdict
from benchmarks.report.measures.measure import Measure, ratio

__all__ = [
    "JUDGED_MEASURES",
    "quality_measures",
    "rule_measures",
    "uncomputed_measures",
    "violation_measures",
]


JUDGED_MEASURES = (
    "채택률",
    "등급 평균",
    "폐기율",
    "헛것률",
    "오귀속률",
    "종류 오류율",
    "판 혼합률",
    "권한 밖 노출률",
)
"""판정자 등급에서 세는 지표입니다. 판정자 검증이 검증됨이 아니면 채택 판단에서 뺍니다."""


_OWNERLESS = "overview-"
"""담당이 없는 회의 분석 섹션의 판정 단위 접두사입니다(`benchmarks/meeting/subjects.py`)."""


def quality_measures(grades: tuple[GradeRecord, ...], workflow: Workflow) -> tuple[Measure, ...]:
    if not grades:
        return tuple(
            Measure(name, 2, "판정 단위", None, 0, 0, "채점 안 함") for name in JUDGED_MEASURES
        )
    valid = [grade for grade in grades if grade.grade is not None]
    missing = len(grades) - len(valid)
    count = len(valid)
    values = [grade.grade or 0 for grade in valid]

    def share(predicate: Any) -> Measure:
        return Measure(
            "", 2, "판정 단위", ratio(sum(1 for g in valid if predicate(g)), count), count, missing
        )

    kind = (
        _rename(share(lambda g: g.fix_tag == FixTag.KIND.value), "종류 오류율")
        if workflow in (Workflow.ANALYSIS, Workflow.LIVE)
        else Measure("종류 오류율", 2, "판정 단위", None, 0, 0, "채팅에는 종류가 없음")
    )
    gates = _gate_measures(grades) if workflow is Workflow.CHAT else ()
    return (
        *gates,
        _rename(share(lambda g: g.grade >= 4), "채택률"),
        Measure("등급 평균", 2, "판정 단위", ratio(sum(values), count), count, missing),
        _rename(share(lambda g: g.grade == 1), "폐기율"),
        _rename(share(lambda g: g.grade == 1 and g.fix_tag == FixTag.EVIDENCE.value), "헛것률"),
        _misattribution(valid, missing, workflow),
        kind,
    )


def _gate_measures(grades: tuple[GradeRecord, ...]) -> tuple[Measure, ...]:
    """등급과 합치지 않는 gate 입니다.

    판정자가 답하지 않은 단위는 결측이고 통과로 세지 않습니다. 해당 없음은 결측이 아니지만 분모에서 뺍니다 —
    넣으면 그 상황이 없던 턴이 통과로 세어져 비율이 묽어집니다.
    """

    def gate(name: str, field: str) -> Measure:
        answers = [getattr(grade, field) for grade in grades]
        excluded = sum(1 for answer in answers if answer == GateAnswer.NOT_APPLICABLE)
        judged = [a for a in answers if a is not None and a != GateAnswer.NOT_APPLICABLE]
        # 옛 기록은 참/거짓 불리언이라 `True` 도 참으로 셉니다.
        failed = sum(1 for answer in judged if answer in (GateAnswer.TRUE, True))
        missing = len(answers) - len(judged) - excluded
        value = ratio(failed, len(judged))
        return Measure(name, 2, "판정 단위", value, len(judged), missing, excluded=excluded)

    return (
        gate("판 혼합률", "stale_as_current"),
        gate("권한 밖 노출률", "outside_scope_undisclosed"),
    )


def _rename(measure: Measure, name: str) -> Measure:
    return Measure(name, measure.layer, measure.unit, measure.value, measure.valid, measure.missing)


def _misattribution(valid: list[GradeRecord], missing: int, workflow: Workflow) -> Measure:
    """담당 태그의 비율입니다. spec 은 담당이 있는 항목만 유효로 셉니다 — 담당 없는 개요를 넣으면 희석됩니다."""
    if workflow is Workflow.LIVE:
        return Measure(
            "오귀속률", 2, "판정 단위", None, 0, 0, "실시간 배치에는 담당 판정 단위가 없음"
        )
    owned = [grade for grade in valid if not grade.unit_id.startswith(_OWNERLESS)]
    excluded = len(valid) - len(owned)
    wrong = sum(1 for grade in owned if grade.fix_tag == FixTag.OWNER.value)
    reason = f"담당 없는 개요 항목 {excluded}건은 뺌" if excluded else ""
    value = ratio(wrong, len(owned))
    return Measure("오귀속률", 2, "판정 단위", value, len(owned), missing + excluded, reason)


def uncomputed_measures(workflow: Workflow, datasets: Path, dataset: str) -> tuple[Measure, ...]:
    """이 이슈에서 셀 수 없는 지표입니다. 행을 두고 사유를 적습니다."""
    if workflow is Workflow.LIVE:
        reason = "명제가 배치 사이에 안 쌓이는 스모크 adapter 라 셀 수 없음"
        return (
            Measure("안 이음률", 2, "배치", None, 0, 0, reason),
            Measure("안 고침률", 2, "배치", None, 0, 0, reason),
            Measure("놓침률", 2, "참조 명제", None, 0, 0, "참조 명제 없음"),
        )
    if workflow is Workflow.ANALYSIS:
        references = load_references(load_card(dataset, root=datasets), root=datasets)
        reason = "참조 대응 판정이 아직 없음" if references else "참조 없음"
        return (Measure("놓침률", 2, "참조 항목", None, 0, 0, reason),)
    if workflow is Workflow.SUMMARY_LOSS:
        return ()
    return (
        Measure("도구 정확도", 2, "턴", None, 0, 0, "아직 계산하지 않음. 규칙 게이트가 맡음"),
        Measure("거절 오류율", 2, "턴", None, 0, 0, "아직 계산하지 않음. 규칙 게이트가 맡음"),
    )


def violation_measures(directory: ExperimentFolder) -> tuple[Measure, ...]:
    """모델 출력 중 계약을 어겨 버린 비율입니다. 규칙 층이라 판정자를 안 거칩니다."""
    batches = [
        batch for row in directory.rows() for batch in row.get("batches", []) if "changes" in batch
    ]
    drops = sum(int(batch["drops"]) for batch in batches)
    outputs = sum(int(batch["raw_delta_count"]) for batch in batches)
    return (Measure("원장 위반률", 1, "모델 출력", ratio(drops, outputs), outputs, 0),)


def rule_measures(records: tuple[RuleCheckRecord, ...]) -> tuple[Measure, ...]:
    """규칙 층 판정의 수입니다. 판정자 몫(`needs_judge`)인 판정은 통과·위반·미적용 어디에도 세지 않습니다.

    규칙 층을 남기지 않은 폴더는 행이 없습니다. 빈 기록을 0 건으로 세면 안 잰 규칙 층이 다 지킨 것처럼 보입니다.
    """
    if not records:
        return ()
    decided = [record for record in records if not record.needs_judge]
    counts = {verdict: sum(1 for r in decided if r.verdict == verdict.value) for verdict in Verdict}
    total = len(records)
    return (
        *(
            Measure(
                f"규칙 {_RULE_VERDICT_NAMES[verdict]} 수", 1, "규칙 판정", float(count), total, 0
            )
            for verdict, count in counts.items()
        ),
        Measure("규칙 판정자 몫 수", 1, "규칙 판정", float(total - len(decided)), total, 0),
    )


_RULE_VERDICT_NAMES = {
    Verdict.SATISFIED: "통과",
    Verdict.VIOLATION: "위반",
    Verdict.NOT_APPLIED: "미적용",
}
