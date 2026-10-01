"""실행 폴더의 성공한 케이스를 판정 단위마다 채점합니다.

판정자 호출은 제품 호출과 다른 계측 키를 쓰고 실행 폴더의 `judge-cassettes/`에 녹음합니다.
판정하지 못한 단위는 빠뜨리지 않고 등급이 빈 행으로 남깁니다.
"""

import hashlib
import json
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from functools import partial
from pathlib import Path

import httpx
import yaml
from langchain_core.language_models import BaseChatModel

from benchmarks.budget.meter import Budget, Meter
from benchmarks.cassette.calls import ModelCalls, calls_for
from benchmarks.cassette.store import Mode
from benchmarks.cassette.transport import Gateway, Touched
from benchmarks.experiment.candidate_evidence import write_candidate_grading
from benchmarks.experiment.manifest import prompt_hashes
from benchmarks.experiment.recording import ExperimentFolder, Row
from benchmarks.grading.claims.judging import ClaimCounts, ClaimSeat, judge_claims
from benchmarks.grading.claims.model_io.rendering import lane_prompt_texts
from benchmarks.grading.claims.sampling import EVERY_CASE, ClaimSampling
from benchmarks.grading.claims.templates import ClaimPromptSnapshot
from benchmarks.grading.execution.context import Graded, GradingOutcome, judge_meter, load_graded
from benchmarks.grading.execution.receipt import build_grading_receipt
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
from benchmarks.grading.models.judge import Grader, Judge, render_system
from benchmarks.grading.models.rubric import RUBRICS, Rubric, Scale, load_rubric, load_scale
from benchmarks.grading.seats import load_claim_seat, load_rule_layer, record_rule_checks
from benchmarks.report.comparison.baseline import fetch_baseline
from benchmarks.settings import BenchmarkSettings, JudgeSource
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
    settings: BenchmarkSettings,
    meter: Meter,
    gateway: Gateway,
    mode: Mode,
    touched: Touched,
) -> AsyncIterator[Grader]:
    """지정한 호출 전략과 설정의 판정자 출처로 등급 판정자를 세웁니다."""
    calls = calls_for(mode, gateway)
    async with _open_folder_judges(graded, meter, calls, touched) as client:
        yield _grader(client, settings, load_rubric(graded.rubric), load_scale())


def _grader(
    client: httpx.AsyncClient, settings: BenchmarkSettings, rubric: Rubric, scale: Scale
) -> Grader:
    """설정의 출처로 등급 판정자를 세웁니다."""
    if settings.judge_source is JudgeSource.CODEX:
        return CodexJudge(_codex_run(settings), render_system(rubric, scale), rubric.gates)
    return Judge(build_gateway_judge(client, settings.judge), rubric, scale)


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
    """채점 결과와 호출 근거를 실행 폴더에 기록합니다.

    Raises:
        ValueError: 후보 채점인데 주장 판정을 건너뛰라고 했습니다. 후보 근거는 모든 케이스의 주장 판정을 요구합니다.
    """
    # 앞 결과를 지운 뒤의 상태를 한 try/finally에 두어 취소돼도 결측·요약·호출 근거를 남깁니다.
    directory = ExperimentFolder(folder)
    graded = load_graded(folder, datasets, settings.grading)
    binding = graded.candidate_binding
    if binding is not None and not claim_sampling.is_full:
        raise ValueError("후보 채점은 주장 판정을 건너뛰거나 표본으로 줄일 수 없습니다")
    inputs = _grading_inputs(graded, settings)
    experiment = graded.experiment
    seat = load_claim_seat(experiment.workflow, experiment.dataset, datasets)
    wants_pair = seat.pair is not None and claim_sampling.cases != 0
    comparison_rows = _comparison_rows(graded, archive) if wants_pair else {}
    layer = load_rule_layer(
        experiment.workflow,
        experiment.dataset,
        datasets,
        case_ids=binding.case_ids if binding is not None else None,
        expectation_sha256=binding.expectation_sha256 if binding is not None else None,
    )
    rule_receipt = record_rule_checks(layer, graded.rows, graded.cases, RuleCheckLog(folder))
    billed = calls.require_budget(directory.judge_cassettes, budget)
    meter = judge_meter(graded, "grade", billed)
    touched = Touched()
    log = GradeLog(folder)
    clear_judgments(directory, log)
    judged: tuple[tuple[int, int], ClaimCounts] | None = None
    try:
        judged = await _judge_folder(
            graded, settings, seat, meter, calls, touched, comparison_rows, inputs, claim_sampling
        )
    finally:
        outcome = (
            GradingOutcome(*judged[0], meter.refusal or "", judged[1])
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
        if binding is not None:
            receipt = build_grading_receipt(
                folder,
                graded,
                binding,
                meter,
                touched,
                calls.mode,
                seat,
                rule_receipt,
                inputs.consumed_sha256,
            )
            write_candidate_grading(folder, binding, receipt)
    return outcome


@dataclass(frozen=True, slots=True)
class _GradingInputs:
    rubric: Rubric
    scale: Scale
    claim_prompts: ClaimPromptSnapshot
    claim_prompt_hashes: dict[str, str]
    """판정 프롬프트를 이 실행의 lane 에서 렌더되는 문장으로 센 해시입니다."""
    consumed_sha256: dict[str, str]


def _grading_inputs(graded: Graded, settings: BenchmarkSettings) -> _GradingInputs:
    binding = graded.candidate_binding
    if binding is None:
        prompts = ClaimPromptSnapshot.load()
        hashes = prompt_hashes(lane_prompt_texts(prompts, graded.experiment.workflow))
        return _GradingInputs(load_rubric(graded.rubric), load_scale(), prompts, hashes, hashes)
    rubric = RUBRICS / f"{binding.rubric}.yaml"
    rubric_bytes = rubric.read_bytes() if rubric.is_file() else b""
    judge = settings.judge_in_use
    judge_sha = _settings_sha(judge.model_dump(mode="json"))
    if judge.model != binding.judge or judge_sha != binding.judge_settings_sha256:
        raise ValueError("candidate grading judge model·settings가 실행 binding과 다릅니다")
    if not rubric_bytes or hashlib.sha256(rubric_bytes).hexdigest() != binding.rubric_sha256:
        raise ValueError("candidate grading rubric bytes가 실행 binding과 다릅니다")
    if graded.rubric != binding.rubric:
        raise ValueError("candidate grading rubric 이름이 실행 binding과 다릅니다")
    claim_judge = settings.claim_judge_in_use
    claim_values = claim_judge.model_dump(mode="json")
    if (
        claim_judge.model != binding.claim_judge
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
    scale_bytes = scale.read_bytes() if scale.is_file() else b""
    if not scale_bytes or hashlib.sha256(scale_bytes).hexdigest() != binding.scale_sha256:
        raise ValueError("candidate grading scale bytes가 실행 binding과 다릅니다")
    claim_prompts = ClaimPromptSnapshot.load()
    claim_hashes = prompt_hashes(lane_prompt_texts(claim_prompts, binding.workflow))
    if claim_hashes != binding.claim_prompt_hashes:
        raise ValueError("candidate grading claim prompt 문장이 실행 binding과 다릅니다")
    return _GradingInputs(
        Rubric.model_validate(yaml.safe_load(rubric_bytes)),
        Scale.model_validate(yaml.safe_load(scale_bytes)),
        claim_prompts,
        claim_hashes,
        {
            "rubric": hashlib.sha256(rubric_bytes).hexdigest(),
            "scale": hashlib.sha256(scale_bytes).hexdigest(),
            **{f"prompt:{name}": digest for name, digest in claim_hashes.items()},
            **{f"transcript:{name}": digest for name, digest in binding.case_content_shas.items()},
        },
    )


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
    inputs: _GradingInputs,
    claim_sampling: ClaimSampling,
) -> tuple[tuple[int, int], ClaimCounts]:
    """등급과 주장 판정이 같은 계측·예산·HTTP 클라이언트를 나눠 씁니다."""
    async with _open_folder_judges(graded, meter, calls, touched) as client:
        judge = _grader(client, settings, inputs.rubric, inputs.scale)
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
