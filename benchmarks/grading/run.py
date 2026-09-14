"""실행 폴더의 성공한 케이스를 판정 단위마다 채점합니다.

판정자 호출은 제품 호출과 다른 계측 키를 쓰고 실행 폴더의 `judge-cassettes/`에 녹음합니다.
판정하지 못한 단위는 빠뜨리지 않고 등급이 빈 행으로 남깁니다.
"""

import hashlib
import json
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from pathlib import Path

import httpx

from benchmarks.budget.meter import Budget, Meter
from benchmarks.cassette.calls import ModelCalls, calls_for
from benchmarks.cassette.store import Mode
from benchmarks.cassette.transport import Gateway, Touched
from benchmarks.experiment.candidate_evidence import write_candidate_grading
from benchmarks.experiment.manifest import prompt_hashes
from benchmarks.experiment.recording import ExperimentFolder, Row
from benchmarks.grading.claims.judging import ClaimCounts, ClaimSeat, judge_claims
from benchmarks.grading.claims.templates import claim_prompt_texts
from benchmarks.grading.execution.context import Graded, GradingOutcome, judge_meter, load_graded
from benchmarks.grading.execution.records import (
    clear_judgments,
    grade_units,
    log_grades,
    mark_interrupted,
    record_judge_calls,
    write_summary,
)
from benchmarks.grading.grades import ClaimLog, GradeLog, RuleCheckLog
from benchmarks.grading.models.client import build_gateway_judge, open_judge_http
from benchmarks.grading.models.judge import Judge
from benchmarks.grading.models.rubric import RUBRICS, load_rubric, load_scale
from benchmarks.grading.seats import load_claim_seat, load_rule_layer, record_rule_checks
from benchmarks.report.comparison.baseline import fetch_baseline
from benchmarks.settings import BenchmarkSettings, JudgeSettings
from benchmarks.storage.archive import ResultArchive

__all__ = [
    "Graded",
    "GradingOutcome",
    "grade_experiment",
    "grade_folder",
    "grade_units",
    "judge_meter",
    "judging",
    "load_graded",
]


@asynccontextmanager
async def judging(
    graded: Graded,
    *,
    judge: JudgeSettings,
    meter: Meter,
    gateway: Gateway,
    mode: Mode,
    touched: Touched,
) -> AsyncIterator[Judge]:
    """지정한 호출 전략으로 판정자를 세웁니다."""
    async with _judging(graded, judge, meter, calls_for(mode, gateway), touched) as found:
        yield found


@asynccontextmanager
async def _judging(
    graded: Graded, judge: JudgeSettings, meter: Meter, calls: ModelCalls, touched: Touched
) -> AsyncIterator[Judge]:
    async with _open_folder_judges(graded, meter, calls, touched) as client:
        yield Judge(build_gateway_judge(client, judge), load_rubric(graded.rubric), load_scale())


def _open_folder_judges(
    graded: Graded, meter: Meter, calls: ModelCalls, touched: Touched
) -> AbstractAsyncContextManager[httpx.AsyncClient]:
    return open_judge_http(ExperimentFolder(graded.folder).judge_cassettes, meter, calls, touched)


async def grade_experiment(
    folder: Path,
    datasets: Path,
    *,
    settings: BenchmarkSettings,
    budget: Budget | None,
    mode: Mode = Mode.RECORD,
    gateway: Gateway = httpx.AsyncHTTPTransport,
) -> GradingOutcome:
    """모드 이름으로 호출 전략을 골라 실행 폴더를 채점합니다."""
    return await grade_folder(
        folder, datasets, settings=settings, budget=budget, calls=calls_for(mode, gateway)
    )


async def grade_folder(
    folder: Path,
    datasets: Path,
    *,
    settings: BenchmarkSettings,
    budget: Budget | None,
    calls: ModelCalls,
    archive: ResultArchive | None = None,
) -> GradingOutcome:
    """채점 결과와 호출 근거를 실행 폴더에 기록합니다."""
    # 앞 결과를 지운 뒤의 상태를 한 try/finally에 두어 취소돼도 결측·요약·호출 근거를 남깁니다.
    directory = ExperimentFolder(folder)
    graded = load_graded(folder, datasets, settings.grading)
    _require_candidate_grading_binding(graded, settings)
    experiment = graded.experiment
    seat = load_claim_seat(experiment.workflow, experiment.dataset, datasets)
    comparison_rows = _comparison_rows(graded, archive) if seat.pair is not None else {}
    binding = graded.candidate_binding
    layer = load_rule_layer(
        experiment.workflow,
        experiment.dataset,
        datasets,
        case_ids=binding.case_ids if binding is not None else None,
        expectation_sha256=binding.expectation_sha256 if binding is not None else None,
    )
    record_rule_checks(layer, graded.rows, graded.cases, RuleCheckLog(folder))
    billed = calls.require_budget(directory.judge_cassettes, budget)
    meter = judge_meter(graded, "grade", billed)
    touched = Touched()
    log = GradeLog(folder)
    clear_judgments(directory, log)
    judged: tuple[tuple[int, int], ClaimCounts] | None = None
    try:
        judged = await _judge_folder(graded, settings, seat, meter, calls, touched, comparison_rows)
    finally:
        outcome = (
            GradingOutcome(*judged[0], meter.refusal or "", judged[1])
            if judged is not None
            else mark_interrupted(graded, log, meter)
        )
        write_summary(directory, outcome, settings.judge.model, graded.rubric, meter, billed)
        record_judge_calls(folder, calls.mode, touched, settings.claim_judge.model)
        if binding is not None:
            write_candidate_grading(folder, binding)
    return outcome


def _require_candidate_grading_binding(graded: Graded, settings: BenchmarkSettings) -> None:
    binding = graded.candidate_binding
    if binding is None:
        return
    rubric = RUBRICS / f"{binding.rubric}.yaml"
    judge_values = settings.judge.model_dump(mode="json")
    judge_sha = _settings_sha(judge_values)
    if settings.judge.model != binding.judge or judge_sha != binding.judge_settings_sha256:
        raise ValueError("candidate grading judge model·settings가 실행 binding과 다릅니다")
    if (
        not rubric.is_file()
        or hashlib.sha256(rubric.read_bytes()).hexdigest() != binding.rubric_sha256
    ):
        raise ValueError("candidate grading rubric bytes가 실행 binding과 다릅니다")
    if graded.rubric != binding.rubric:
        raise ValueError("candidate grading rubric 이름이 실행 binding과 다릅니다")
    claim_values = settings.claim_judge.model_dump(mode="json")
    if (
        settings.claim_judge.model != binding.claim_judge
        or _settings_sha(claim_values) != binding.claim_judge_settings_sha256
    ):
        raise ValueError("candidate grading claim judge model·settings가 실행 binding과 다릅니다")
    if (
        settings.grading.live_context_lines != binding.live_context_lines
        or _settings_sha(settings.grading.model_dump(mode="json"))
        != binding.grading_settings_sha256
    ):
        raise ValueError("candidate grading context 설정이 실행 binding과 다릅니다")
    scale = RUBRICS / "scale.yaml"
    if (
        not scale.is_file()
        or hashlib.sha256(scale.read_bytes()).hexdigest() != binding.scale_sha256
    ):
        raise ValueError("candidate grading scale bytes가 실행 binding과 다릅니다")
    if prompt_hashes(claim_prompt_texts()) != binding.claim_prompt_hashes:
        raise ValueError("candidate grading claim prompt bytes가 실행 binding과 다릅니다")


def _settings_sha(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


async def _judge_folder(
    graded: Graded,
    settings: BenchmarkSettings,
    seat: ClaimSeat,
    meter: Meter,
    calls: ModelCalls,
    touched: Touched,
    comparison_rows: dict[str, Row],
) -> tuple[tuple[int, int], ClaimCounts]:
    """등급과 주장 판정이 같은 계측·예산·HTTP 클라이언트를 나눠 씁니다."""
    async with _open_folder_judges(graded, meter, calls, touched) as client:
        rubric = load_rubric(graded.rubric)
        judge = Judge(build_gateway_judge(client, settings.judge), rubric, load_scale())
        counts = await log_grades(graded, judge, GradeLog(graded.folder), meter)
        claims = await judge_claims(
            seat,
            graded.ok_rows(),
            graded.cases,
            model=build_gateway_judge(client, settings.claim_judge),
            meter=meter,
            log=ClaimLog(graded.folder),
            comparison_rows=comparison_rows,
        )
    return counts, claims


def _comparison_rows(graded: Graded, archive: ResultArchive | None) -> dict[str, Row]:
    """후보 정의가 가리킨 기준선의 성공 기록을 케이스 id로 찾습니다."""
    reference = graded.experiment.baseline
    if reference is None:
        return {}
    folder = fetch_baseline(reference, graded.folder.parent, archive)
    return {row["case_id"]: row for row in ExperimentFolder(folder).rows() if row.get("ok") is True}
