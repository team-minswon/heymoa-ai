"""채점의 행·요약·manifest 기록입니다."""

import json
from collections.abc import AsyncGenerator, Iterable
from pathlib import Path

from benchmarks.budget.meter import Budget, Meter
from benchmarks.cassette.store import Mode
from benchmarks.cassette.transport import Touched
from benchmarks.experiment.manifest import (
    NOT_BILLED,
    ExperimentRecord,
    served_of,
    usage_of,
)
from benchmarks.experiment.recording import ExperimentFolder, Row
from benchmarks.grading.claims.sampling import ClaimSampling
from benchmarks.grading.execution.context import Graded, GradingOutcome
from benchmarks.grading.grades import ClaimLog, GradeLog, GradeRecord
from benchmarks.grading.models.judge import Grader, Subject


def clear_judgments(directory: ExperimentFolder, log: GradeLog) -> None:
    log.reset()
    ClaimLog(directory.folder).reset()
    for derived in (directory.grading, directory.verification, directory.understanding):
        derived.unlink(missing_ok=True)


def record_judge_calls(
    folder: Path,
    mode: Mode,
    touched: Touched,
    claim_model: str,
    claim_prompt_hashes: dict[str, str],
) -> None:
    record = ExperimentRecord.read(folder)
    record.judge_mode = mode.value
    record.judge_served = served_of(touched)
    record.claim_judge_model = claim_model
    record.claim_prompt_hashes = claim_prompt_hashes
    record.write(folder)


async def log_grades(graded: Graded, judge: Grader, log: GradeLog, meter: Meter) -> tuple[int, int]:
    graded_count = missing = 0
    async for entry in grade_units(graded, judge, meter, graded.ok_rows()):
        log.append(entry)
        if entry.grade is None:
            missing += 1
        else:
            graded_count += 1
    return graded_count, missing


async def grade_units(
    graded: Graded, judge: Grader, meter: Meter, rows: Iterable[Row]
) -> AsyncGenerator[GradeRecord]:
    """상한 이후의 단위도 멈춘 이유가 있는 결측 행으로 남깁니다."""
    for row, subject in graded.units(rows):
        if meter.refusal is None:
            yield await _grade_one(judge, row, subject, graded.rubric)
        else:
            yield _missing(row, subject, graded.rubric, f"채점 멈춤: {meter.refusal}")


def mark_interrupted(graded: Graded, log: GradeLog, meter: Meter) -> GradingOutcome:
    """중단 전에 기록하지 못한 단위를 결측 행으로 채웁니다."""
    reason = "채점이 끝나기 전에 중단됐습니다"
    stopped_by = f"{reason}: {meter.refusal}" if meter.refusal else reason
    logged = {(record.condition, record.case_id, record.unit_id) for record in log.read()}
    for row, subject in graded.units(graded.ok_rows()):
        if (row["condition"], row["case_id"], subject.unit_id) not in logged:
            log.append(_missing(row, subject, graded.rubric, f"채점 멈춤: {stopped_by}"))
    records = log.read()
    counted = sum(1 for record in records if record.grade is not None)
    return GradingOutcome(counted, len(records) - counted, stopped_by)


def write_summary(
    directory: ExperimentFolder,
    outcome: GradingOutcome,
    judge_model: str,
    rubric: str,
    meter: Meter,
    budget: Budget | None,
    sampling: ClaimSampling,
) -> None:
    summary = {
        "judge_model": judge_model,
        "rubric": rubric,
        "graded": outcome.graded,
        "missing": outcome.missing,
        "stopped_by": outcome.stopped_by,
        "claims": {
            "judged": outcome.claims.judged,
            "missing": outcome.claims.missing,
            "skipped_cases": outcome.claims.skipped_cases,
            "sample": {"cases": sampling.cases, "seed": sampling.seed},
        },
        "usage": usage_of(meter),
        "pricing_hash": budget.pricing.fingerprint if budget else NOT_BILLED,
        "cap_usd": str(budget.cap_usd) if budget else NOT_BILLED,
        "overspent_usd": str(meter.overspent_usd) if budget else NOT_BILLED,
    }
    directory.grading.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


async def _grade_one(judge: Grader, row: Row, subject: Subject, rubric: str) -> GradeRecord:
    try:
        judgment = await judge.grade(subject)
    except Exception as error:  # noqa: BLE001 — 못 판정한 단위도 결측으로 남기고 계속합니다.
        return _missing(row, subject, rubric, f"{type(error).__name__}: {error}")
    return GradeRecord(
        row["condition"],
        row["case_id"],
        subject.unit_id,
        rubric,
        judgment.grade,
        judgment.fix_tag.value,
        judgment.reason,
        judgment.safety_failure,
        judgment.schema_failure,
        judgment.korean_s1,
        judgment.korean_s2,
        judgment.content_preservation_failure,
        judgment.stale_as_current,
        judgment.outside_scope_undisclosed,
    )


def _missing(row: Row, subject: Subject, rubric: str, reason: str) -> GradeRecord:
    return GradeRecord(
        row["condition"], row["case_id"], subject.unit_id, rubric, None, None, reason
    )
