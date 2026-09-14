"""실행 폴더 하나를 판정자로 채점합니다.

**판정자 호출도 계측을 지납니다.** 원장에는 판정자 자리로 적히고, 상한은 `<실험 이름>:<용도>` 로
따로 셉니다 — 제품 호출과 같은 이름을 쓰면 제품이 쓴 만큼 채점이 막힙니다. 카세트는 쓰지
않습니다. 잡음 바닥을 재려면 같은 입력으로 판정자를 실제로 두 번 불러야 합니다.

**실패한 케이스는 판정하지 않습니다.** 그것은 실패율로 셉니다. 판정을 못 한 단위는 등급이 빈 채로
`grades.jsonl` 에 남습니다.
"""

import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from benchmarks.budget.ledger import Role
from benchmarks.budget.meter import Budget, Meter
from benchmarks.cassette.store import FileCassette, Mode
from benchmarks.cassette.transport import build_cassette_transport
from benchmarks.experiment.adapters import ADAPTERS
from benchmarks.experiment.definition import Experiment, Workflow, load_experiment
from benchmarks.experiment.manifest import ExperimentRecord, usage_of
from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.grading.client import build_judge_model
from benchmarks.grading.grades import GradeLog, GradeRecord
from benchmarks.grading.judge import Judge, Subject
from benchmarks.grading.rubric import load_rubric, load_scale
from benchmarks.grading.subjects import analysis_subjects, chat_subjects, live_subjects
from heymoa.infrastructure.config.settings import LlmSettings

__all__ = [
    "RUBRIC_OF",
    "Graded",
    "GradingOutcome",
    "grade_experiment",
    "grade_one",
    "judge_meter",
    "judging",
    "load_graded",
]

Row = dict[str, Any]
Gateway = Callable[[], httpx.AsyncBaseTransport]

JUDGE_TIMEOUT_SECONDS = 120.0
"""판정 한 번의 상한입니다. 전사 전체를 맥락으로 보므로 짧게 잡지 않습니다."""

RUBRIC_OF = {
    Workflow.ANALYSIS: "analysis-item",
    Workflow.CHAT: "chat-turn",
    Workflow.LIVE: "live-batch",
}
"""자리마다 채점에 쓰는 루브릭입니다."""

_SUBJECTS: dict[Workflow, Callable[[Row, Any], tuple[Subject, ...]]] = {
    Workflow.ANALYSIS: analysis_subjects,
    Workflow.CHAT: chat_subjects,
    Workflow.LIVE: live_subjects,
}


@dataclass(frozen=True, slots=True)
class Graded:
    """채점할 실행 폴더를 읽어 둔 것입니다."""

    folder: Path
    experiment: Experiment
    sequence: int
    cases: dict[str, Any]
    rows: tuple[Row, ...]

    @property
    def rubric(self) -> str:
        return RUBRIC_OF[self.experiment.workflow]

    def ok_rows(self) -> tuple[Row, ...]:
        return tuple(row for row in self.rows if row["ok"])

    def subjects(self, row: Row) -> tuple[Subject, ...]:
        return _SUBJECTS[self.experiment.workflow](row, self.cases[row["case_id"]])


@dataclass(frozen=True, slots=True)
class GradingOutcome:
    """채점 한 번의 결과입니다."""

    graded: int
    missing: int
    stopped_by: str


def load_graded(folder: Path, datasets: Path) -> Graded:
    experiment = load_experiment(folder / "definition.yaml")
    loaded = ADAPTERS[experiment.workflow].load(experiment.dataset, datasets)
    return Graded(
        folder,
        experiment,
        ExperimentRecord.read(folder).sequence,
        dict(loaded.cases),
        ExperimentFolder(folder).rows(),
    )


def judge_meter(graded: Graded, purpose: str, budget: Budget) -> Meter:
    """판정자 호출의 계측입니다. 원장 키는 `<실험 이름>:<purpose>` 입니다."""
    return Meter(f"{graded.experiment.name}:{purpose}", graded.sequence, budget)


@asynccontextmanager
async def judging(
    graded: Graded, *, judge_model: str, meter: Meter, gateway: Gateway
) -> AsyncIterator[Judge]:
    """판정자를 세웁니다. 계측은 부르는 쪽이 먼저 만들어 넘겨, 조립이 실패해도 그 실행을 기록할 수 있게 합니다."""
    settings = LlmSettings()
    transport = build_cassette_transport(
        Mode.LIVE, FileCassette(graded.folder), gateway(), meter=meter, role=Role.JUDGE
    )
    async with httpx.AsyncClient(transport=transport) as client:
        model = build_judge_model(
            judge_model,
            settings.api_key.get_secret_value() or "benchmark",
            settings.base_url,
            timeout_seconds=JUDGE_TIMEOUT_SECONDS,
            max_retries=0,
            http_async_client=client,
        )
        yield Judge(model, load_rubric(graded.rubric), load_scale())


async def grade_experiment(
    folder: Path,
    datasets: Path,
    *,
    judge_model: str,
    budget: Budget,
    gateway: Gateway = httpx.AsyncHTTPTransport,
) -> GradingOutcome:
    """실행 폴더의 성공한 케이스를 판정 단위마다 채점합니다."""
    graded = load_graded(folder, datasets)
    meter = judge_meter(graded, "grade", budget)
    log = GradeLog(folder)
    log.reset()
    # 요약과 검증은 앞 채점의 것이라, 다시 채점하면 끝나기 전에도 이 폴더에 남아 있으면 안 됩니다.
    for derived in ("grading.json", "verification.json"):
        (folder / derived).unlink(missing_ok=True)
    counts: tuple[int, int] | None = None
    finished = False
    try:
        async with judging(graded, judge_model=judge_model, meter=meter, gateway=gateway) as judge:
            counts = await _grade_rows(graded, judge, log, meter)
        finished = True
    finally:
        # 지운 요약 자리를 어떻게 끝나든 이번 실행으로 채웁니다. 조립·종료 실패와 취소도 여기로 옵니다.
        outcome = (
            GradingOutcome(*counts, meter.refusal or "")
            if finished and counts is not None
            else _interrupted(graded, log, meter)
        )
        _write_summary(folder, outcome, judge_model, graded.rubric, meter, budget)
    return outcome


async def _grade_rows(graded: Graded, judge: Judge, log: GradeLog, meter: Meter) -> tuple[int, int]:
    """상한에 걸린 뒤의 단위는 판정자를 안 부르고 멈춘 이유로 결측을 적습니다. 빼면 결측이 줄어 보입니다."""
    graded_count = missing = 0
    for row in graded.ok_rows():
        for subject in graded.subjects(row):
            if meter.refusal is None:
                entry = await grade_one(judge, row, subject, graded.rubric)
            else:
                entry = _stopped(row, subject, graded.rubric, meter.refusal)
            log.append(entry)
            if entry.grade is None:
                missing += 1
            else:
                graded_count += 1
    return graded_count, missing


def _stopped(row: Row, subject: Subject, rubric: str, refusal: str) -> GradeRecord:
    reason = f"채점 멈춤: {refusal}"
    return GradeRecord(
        row["condition"], row["case_id"], subject.unit_id, rubric, None, None, reason
    )


async def grade_one(judge: Judge, row: Row, subject: Subject, rubric: str) -> GradeRecord:
    """단위 하나를 판정합니다. 못 하면 등급이 빈 기록을 돌려줍니다."""
    try:
        judgment = await judge.grade(subject)
    except Exception as error:  # noqa: BLE001 — 판정을 못 한 단위도 결측으로 남기고 계속합니다.
        reason = f"{type(error).__name__}: {error}"
        return GradeRecord(
            row["condition"], row["case_id"], subject.unit_id, rubric, None, None, reason
        )
    return GradeRecord(
        row["condition"],
        row["case_id"],
        subject.unit_id,
        rubric,
        judgment.grade,
        judgment.fix_tag.value,
        judgment.reason,
    )


def _interrupted(graded: Graded, log: GradeLog, meter: Meter) -> GradingOutcome:
    """끝나기 전에 멈춘 채점의 결과입니다. 못 한 단위도 멈춘 이유로 한 줄씩 남겨 결측이 사라지지 않게 합니다."""
    reason = "채점이 끝나기 전에 중단됐습니다"
    stopped_by = f"{reason}: {meter.refusal}" if meter.refusal else reason
    logged = {(record.condition, record.case_id, record.unit_id) for record in log.read()}
    for row in graded.ok_rows():
        for subject in graded.subjects(row):
            if (row["condition"], row["case_id"], subject.unit_id) not in logged:
                log.append(_stopped(row, subject, graded.rubric, stopped_by))
    records = log.read()
    counted = sum(1 for record in records if record.grade is not None)
    return GradingOutcome(counted, len(records) - counted, stopped_by)


def _write_summary(
    folder: Path,
    outcome: GradingOutcome,
    judge_model: str,
    rubric: str,
    meter: Meter,
    budget: Budget,
) -> None:
    summary = {
        "judge_model": judge_model,
        "rubric": rubric,
        "graded": outcome.graded,
        "missing": outcome.missing,
        "stopped_by": outcome.stopped_by,
        "usage": usage_of(meter),
        "pricing_hash": budget.pricing.fingerprint,
        "cap_usd": str(budget.cap_usd),
        "overspent_usd": str(meter.overspent_usd),
    }
    (folder / "grading.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
