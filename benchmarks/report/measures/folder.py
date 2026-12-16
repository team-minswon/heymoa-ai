"""실행 폴더 하나에서 지표를 셉니다.

**결측을 0 으로 세지 않습니다.** 유효 범위 밖 단위는 분모에서 빼고 사유를 붙이며, 이 이슈에서 셀 수
없는 지표도 행을 두고 사유를 적습니다. 빈 칸을 0 으로 채우면 안 잰 것이 잘한 것처럼 보입니다.
"""

import re
from dataclasses import replace
from pathlib import Path
from typing import Any

from benchmarks.datasets.card import load_card
from benchmarks.experiment.definition import Experiment, Workflow, load_experiment
from benchmarks.experiment.manifest import ExperimentRecord
from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.grading.grades import ClaimLog, GradeLog, RuleCheckLog
from benchmarks.grading.models.judge_text import load_judge_text
from benchmarks.grading.seats import load_claim_seat
from benchmarks.grading.verification.state import VerificationState
from benchmarks.report.measures.claim_metrics import claim_measures
from benchmarks.report.measures.latency import latency_measure
from benchmarks.report.measures.measure import Measure, Measured
from benchmarks.report.measures.quality import (
    answer_measures,
    quality_measures,
    rule_measures,
    uncomputed_measures,
    understanding_measures,
    violation_measures,
)
from benchmarks.report.measures.structure import fallback_measures, structure_measures
from benchmarks.report.measures.unit_metrics import unit_measures

__all__ = ["measure_folder"]


_LANGUAGE = re.compile(r"language:\s*(\w+)")


def measure_folder(folder: Path, datasets: Path) -> Measured:
    """폴더의 manifest·records·grades·grading 을 읽어 지표를 셉니다. 모델을 부르지 않습니다."""
    directory = ExperimentFolder(folder)
    experiment = load_experiment(directory.definition)
    record = ExperimentRecord.read(folder)
    grades = GradeLog(folder).read()
    grading = directory.read_grading()
    workflow = experiment.workflow
    rule_checks = RuleCheckLog(folder).read()
    measures = (
        *structure_measures(record, grading),
        *(fallback_measures(directory) if workflow is Workflow.MEETING_SUMMARY else ()),
        *(answer_measures(rule_checks) if workflow is Workflow.CHAT else ()),
        *quality_measures(grades, workflow),
        *uncomputed_measures(workflow, datasets, experiment.dataset),
        latency_measure(workflow, record.mode),
        *(
            violation_measures(directory)
            if workflow in (Workflow.LIVE, Workflow.SUMMARY_LOSS)
            else ()
        ),
        *rule_measures(rule_checks),
        *_claim_measures(directory, grading, experiment, datasets),
        *unit_measures(directory, experiment.dataset, datasets),
        *understanding_measures(directory),
    )
    check = directory.read_verification()
    return Measured(
        folder.name,
        record.run,
        record.workflow,
        record.dataset,
        record.mode,
        _language(datasets, experiment.dataset),
        experiment.bands,
        experiment.bands_reason,
        _verification(check),
        check,
        measures,
    )


def _claim_measures(
    directory: ExperimentFolder,
    grading: dict[str, Any] | None,
    experiment: Experiment,
    datasets: Path,
) -> tuple[Measure, ...]:
    """주장 판정을 남긴 폴더만 셉니다. 채점 전이나 주장 판정 전의 기록과 비교할 때 행이 한쪽에만 서지 않게 합니다.

    등급만 채점한 폴더도 주장 판정 전과 같게 행을 세우지 않습니다. 표본으로 판정했으면 건너뛴 케이스를
    사유에 적습니다 — 건너뛴 케이스는 결측이 아니라 분모 밖입니다.
    """
    claims = (grading or {}).get("claims") or {}
    if not directory.claims.is_file() or claims.get("sample", {}).get("cases") == 0:
        return ()
    text = load_judge_text(experiment.language)
    tasks = load_claim_seat(experiment.workflow, experiment.dataset, datasets, text).tasks
    measures = claim_measures(ClaimLog(directory.folder).read(), tasks)
    skipped = int(claims.get("skipped_cases", 0))
    if not skipped:
        return measures
    note = f"주장 판정은 케이스 표본입니다(건너뛴 케이스 {skipped})"
    return tuple(
        replace(measure, reason="; ".join(filter(None, (measure.reason, note))))
        for measure in measures
    )


def _verification(check: dict[str, Any] | None) -> str:
    """검증 결과의 전체 상태입니다. 상태를 적지 않은 옛 검증은 통과였어도 미검증으로 읽습니다."""
    if check is None:
        return "검증 안 함"
    state = check.get("state")
    return state if isinstance(state, str) else VerificationState.UNVERIFIED.value


def _language(datasets: Path, dataset: str) -> str:
    found = _LANGUAGE.search(load_card(dataset, root=datasets).description)
    return found.group(1) if found else "미상"
