"""실행 폴더의 성공한 케이스를 판정 단위마다 채점합니다.

판정자 호출은 제품 호출과 다른 계측 키를 쓰고 실행 폴더의 `judge-cassettes/`에 녹음합니다.
판정하지 못한 단위는 빠뜨리지 않고 등급이 빈 행으로 남깁니다.
"""

from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from functools import partial
from pathlib import Path

import httpx
from langchain_core.language_models import BaseChatModel

from benchmarks.budget.meter import Budget, Meter
from benchmarks.cassette.calls import ModelCalls, calls_for
from benchmarks.cassette.store import Mode
from benchmarks.cassette.transport import Gateway, Touched
from benchmarks.experiment.definition import Experiment, Workflow
from benchmarks.experiment.manifest import prompt_hashes
from benchmarks.experiment.recording import ExperimentFolder, Row
from benchmarks.grading.claims.judging import ClaimCounts, ClaimSeat, judge_claims
from benchmarks.grading.claims.model_io.rendering import lane_prompt_texts
from benchmarks.grading.claims.sampling import EVERY_CASE, ClaimSampling
from benchmarks.grading.claims.templates import ClaimPromptSnapshot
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
from benchmarks.grading.models.codex import CodexJudge, CodexRun, CodexStructuredModel, run_codex
from benchmarks.grading.models.decisions import build_decisions_judge
from benchmarks.grading.models.families import SubscriptionFamilies
from benchmarks.grading.models.judge import Grader, Judge, render_system
from benchmarks.grading.models.judge_text import JudgeText
from benchmarks.grading.models.rubric import Rubric, Scale
from benchmarks.grading.seats import load_claim_seat, load_rule_layer, record_rule_checks
from benchmarks.grading.understanding import UnderstandingOutcome, judge_folder_understanding
from benchmarks.grading.units.gold import load_gold
from benchmarks.grading.units.layer import UnitsOutcome, match_folder_units
from benchmarks.languages import load_language_pack
from benchmarks.report.comparison.baseline import fetch_baseline
from benchmarks.settings import BenchmarkSettings, JudgeSource
from benchmarks.storage.archive import ResultArchive
from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.config.settings import LlmSettings

_UNITS_CACHE = "live-units-grade"
_UNDERSTANDING_CACHE = "meeting-understanding-grade"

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
    settings: BenchmarkSettings,
    meter: Meter,
    gateway: Gateway,
    mode: Mode,
    touched: Touched,
) -> AsyncIterator[Grader]:
    """지정한 호출 전략과 설정의 판정자 출처로 등급 판정자를 세웁니다."""
    calls = calls_for(mode, gateway)
    async with _open_folder_judges(graded, meter, calls, touched) as client:
        pack = load_language_pack(graded.experiment.language)
        yield _grader(client, settings, pack.rubric(graded.rubric), pack.scale(), pack.judge_text)


def _grader(
    client: httpx.AsyncClient,
    settings: BenchmarkSettings,
    rubric: Rubric,
    scale: Scale,
    text: JudgeText,
) -> Grader:
    """설정의 출처로 등급 판정자를 세웁니다. 판정 자원의 언어는 실행 정의의 언어입니다."""
    if settings.judge_source is JudgeSource.CODEX:
        return CodexJudge(
            _codex_run(settings), render_system(rubric, scale, text), text, rubric.gates
        )
    if settings.judge_source is JudgeSource.DECISIONS:
        return build_decisions_judge(client, LlmSettings(), settings.judge, rubric, text)
    return Judge(build_gateway_judge(client, settings.judge), rubric, scale, text)


def _claim_model(client: httpx.AsyncClient, settings: BenchmarkSettings) -> BaseChatModel:
    """설정의 출처로 주장 판정자를 세웁니다."""
    if settings.judge_source is JudgeSource.CODEX:
        return CodexStructuredModel(run=_codex_run(settings))
    return build_gateway_judge(client, settings.claim_judge)


def _codex_run(settings: BenchmarkSettings) -> CodexRun:
    codex = settings.codex_judge
    return partial(
        run_codex, model=codex.model, effort=codex.effort, timeout_seconds=codex.timeout_seconds
    )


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
    claim_sampling: ClaimSampling = EVERY_CASE,
) -> GradingOutcome:
    """채점 결과와 호출 근거를 실행 폴더에 기록합니다."""
    # 앞 결과를 지운 뒤의 상태를 한 try/finally에 두어 취소돼도 결측·요약·호출 근거를 남깁니다.
    directory = ExperimentFolder(folder)
    graded = load_graded(folder, datasets, settings.grading)
    inputs = _grading_inputs(graded)
    experiment = graded.experiment
    seat = load_claim_seat(experiment.workflow, experiment.dataset, datasets, inputs.judge_text)
    wants_pair = seat.pair is not None and claim_sampling.cases != 0
    comparison_rows = _comparison_rows(graded, archive) if wants_pair else {}
    # 정답을 받지 않았으면 과금되는 판정 전에 멈춥니다.
    gold = load_gold(experiment.dataset, datasets) if experiment.workflow is Workflow.LIVE else None
    layer = load_rule_layer(experiment.workflow, experiment.dataset, datasets, experiment.language)
    record_rule_checks(layer, graded.rows, graded.cases, RuleCheckLog(folder))
    billed = calls.require_budget(directory.judge_cassettes, budget)
    meter = judge_meter(graded, "grade", billed)
    touched = Touched()
    log = GradeLog(folder)
    clear_judgments(directory, log)
    judged: tuple[tuple[int, int], ClaimCounts] | None = None
    units: UnitsOutcome | None = None
    understood: UnderstandingOutcome | None = None
    try:
        judged = await _judge_folder(
            graded, settings, seat, meter, calls, touched, comparison_rows, inputs, claim_sampling
        )
        if gold is not None:
            families = SubscriptionFamilies(settings.unit_judges, _UNITS_CACHE)
            units = await match_folder_units(
                folder, gold, graded.ok_rows(), graded.cases, families.ask
            )
        if _judges_understanding(experiment):
            families = SubscriptionFamilies(settings.unit_judges, _UNDERSTANDING_CACHE)
            understood = await judge_folder_understanding(
                folder, graded.ok_rows(), graded.cases, families.ask
            )
    finally:
        outcome = (
            GradingOutcome(*judged[0], meter.refusal or "", judged[1], units, understood)
            if judged is not None
            else mark_interrupted(graded, log, meter)
        )
        judge_model = settings.judge_in_use.model
        write_summary(directory, outcome, judge_model, graded.rubric, meter, billed, claim_sampling)
        record_judge_calls(
            folder,
            calls.mode,
            touched,
            settings.claim_judge_in_use.model,
            inputs.claim_prompt_hashes,
        )
    return outcome


def _judges_understanding(experiment: Experiment) -> bool:
    """핵심 이해 판정은 영어 요약 축에만 옮겼습니다. 한국어 채점은 옮기기 전과 같은 판정만 부릅니다."""
    return experiment.workflow is Workflow.MEETING_SUMMARY and experiment.language is Language.EN


@dataclass(frozen=True, slots=True)
class _GradingInputs:
    rubric: Rubric
    scale: Scale
    judge_text: JudgeText
    claim_prompts: ClaimPromptSnapshot
    claim_prompt_hashes: dict[str, str]
    """판정 프롬프트를 이 실행의 lane 에서 렌더되는 문장으로 센 해시입니다."""


def _grading_inputs(graded: Graded) -> _GradingInputs:
    prompts = ClaimPromptSnapshot.load(graded.experiment.language)
    hashes = prompt_hashes(lane_prompt_texts(prompts, graded.experiment.workflow))
    pack = load_language_pack(graded.experiment.language)
    return _GradingInputs(
        pack.rubric(graded.rubric), pack.scale(), pack.judge_text, prompts, hashes
    )


async def _judge_folder(
    graded: Graded,
    settings: BenchmarkSettings,
    seat: ClaimSeat,
    meter: Meter,
    calls: ModelCalls,
    touched: Touched,
    comparison_rows: dict[str, Row],
    inputs: _GradingInputs,
    claim_sampling: ClaimSampling,
) -> tuple[tuple[int, int], ClaimCounts]:
    """등급과 주장 판정이 같은 계측·예산·HTTP 클라이언트를 나눠 씁니다."""
    async with _open_folder_judges(graded, meter, calls, touched) as client:
        judge = _grader(client, settings, inputs.rubric, inputs.scale, inputs.judge_text)
        counts = await log_grades(graded, judge, GradeLog(graded.folder), meter)
        claims = await judge_claims(
            seat,
            graded.ok_rows(),
            graded.cases,
            model=_claim_model(client, settings),
            meter=meter,
            log=ClaimLog(graded.folder),
            comparison_rows=comparison_rows,
            prompt_snapshot=inputs.claim_prompts,
            sampling=claim_sampling,
        )
    return counts, claims


def _comparison_rows(graded: Graded, archive: ResultArchive | None) -> dict[str, Row]:
    """후보 정의가 가리킨 기준선의 성공 기록을 케이스 id로 찾습니다."""
    reference = graded.experiment.baseline
    if reference is None:
        return {}
    folder = fetch_baseline(reference, graded.folder.parent, archive)
    return {row["case_id"]: row for row in ExperimentFolder(folder).rows() if row.get("ok") is True}
