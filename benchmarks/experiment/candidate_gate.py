"""Candidate bundle의 승인·순서·노출 경계입니다."""

from pathlib import Path

import yaml

from benchmarks.cassette.store import Mode
from benchmarks.experiment.candidate_bundle import (
    CandidateBundle,
    DataClass,
    ExperimentPhase,
    HoldoutPart,
    bundle_hash,
    bundle_problems,
    load_bundle,
)
from benchmarks.experiment.definition import Experiment
from benchmarks.experiment.design_review import (
    DesignReview,
    HoldoutAExposure,
    load_review,
    review_problems,
)
from benchmarks.experiment.execution_ledger import ExecutionEntry, ExecutionLedger, ExecutionStatus

__all__ = ["problems_of", "record_execution"]


def problems_of(
    experiment: Experiment, definitions: Path, ledger_path: Path | None
) -> tuple[str, ...]:
    """승인·phase·lane·holdout·artifact를 결과 폴더를 열기 전에 확인합니다."""
    if experiment.candidate_bundle is None:
        return ()
    try:
        bundle_path = _inside(definitions, experiment.candidate_bundle)
        review = load_review(_inside(definitions, experiment.design_review or ""))
        bundle = load_bundle(bundle_path)
    except (OSError, ValueError, yaml.YAMLError) as error:
        return (f"candidate bundle 또는 design review를 읽지 못했습니다: {error}",)
    problems = [*bundle_problems(bundle, bundle_path.parent), *review_problems(bundle, review)]
    problems.extend(_execution_declaration_problems(experiment, bundle))
    try:
        problems.extend(_phase_problems(experiment, bundle, review, ledger_path))
    except (OSError, ValueError) as error:
        problems.append(f"candidate execution ledger를 읽지 못했습니다: {error}")
    return tuple(problems)


def _inside(definitions: Path, relative: str) -> Path:
    root = definitions.resolve()
    path = (definitions / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"정의 폴더 밖의 candidate 파일입니다: {relative}")
    return path


def _execution_declaration_problems(experiment: Experiment, bundle: CandidateBundle) -> list[str]:
    lane = experiment.experimental_lane or ""
    problems = []
    if lane not in bundle.experimental_lanes:
        problems.append(f"candidate bundle에 선언하지 않은 lane입니다: {lane}")
    if experiment.data_class is DataClass.MEETING_BODY and experiment.mode is not Mode.REPLAY:
        problems.append("실제 회의 본문은 외부 provider로 보내지 않습니다")
    if lane in bundle.retrieval.required_lanes and not experiment.retrieval_execution:
        problems.append(f"retrieval lane은 실제 검색 실행을 선언해야 합니다: {lane}")
    return problems


def _phase_problems(
    experiment: Experiment,
    bundle: CandidateBundle,
    review: DesignReview,
    ledger_path: Path | None,
) -> list[str]:
    phase = experiment.phase
    if phase is None:
        return ["candidate 실행 phase가 없습니다"]
    if phase is ExperimentPhase.DESIGN_REVIEW:
        return ["design_review 단계에서는 실험을 실행하지 않습니다"]
    if ledger_path is None:
        return ["candidate 실행의 단일 execution ledger가 없습니다"]
    finished = _finished_phases(bundle, ledger_path)
    return [
        *_sequence_problems(experiment, phase, finished),
        *_holdout_problems(experiment, phase, review, finished),
    ]


def _finished_phases(bundle: CandidateBundle, ledger_path: Path) -> set[str]:
    return {
        entry.phase
        for entry in ExecutionLedger(ledger_path).entries(
            bundle.candidate_bundle, bundle_hash(bundle)
        )
        if entry.status == ExecutionStatus.FINISHED.value and not entry.reason
    }


def _sequence_problems(
    experiment: Experiment, phase: ExperimentPhase, finished: set[str]
) -> list[str]:
    expected = {ExperimentPhase.SMOKE_1: 1, ExperimentPhase.SMOKE_2: 2, ExperimentPhase.SMOKE_4: 4}
    required = {
        ExperimentPhase.SMOKE_2: ExperimentPhase.SMOKE_1,
        ExperimentPhase.SMOKE_4: ExperimentPhase.SMOKE_2,
        ExperimentPhase.HOLDOUT_A: ExperimentPhase.SMOKE_4,
        ExperimentPhase.HOLDOUT_B: ExperimentPhase.HOLDOUT_A,
    }
    problems = []
    if (cases := expected.get(phase)) is not None and experiment.max_cases != cases:
        problems.append(f"{phase.value}는 max_cases={cases}이어야 합니다")
    if (predecessor := required.get(phase)) is not None and predecessor.value not in finished:
        problems.append(f"{predecessor.value} 완료 전에는 {phase.value}를 실행하지 않습니다")
    return problems


def _holdout_problems(
    experiment: Experiment, phase: ExperimentPhase, review: DesignReview, finished: set[str]
) -> list[str]:
    expected = {
        ExperimentPhase.HOLDOUT_A: HoldoutPart.A,
        ExperimentPhase.HOLDOUT_B: HoldoutPart.B,
    }.get(phase, HoldoutPart.NONE)
    problems = []
    if experiment.holdout is not expected:
        problems.append(f"{phase.value}의 holdout은 {expected.value}이어야 합니다")
    single_a = review.holdout_a_exposure is HoldoutAExposure.ENFORCE_SINGLE
    if phase is ExperimentPhase.HOLDOUT_A and single_a and phase.value in finished:
        problems.append("review 판정에 따라 holdout A도 같은 bundle hash에서 한 번만 실행합니다")
    if phase is ExperimentPhase.HOLDOUT_B and phase.value in finished:
        problems.append("잠근 holdout B는 같은 bundle hash에서 한 번만 실행합니다")
    return problems


def record_execution(
    experiment: Experiment,
    definitions: Path,
    ledger_path: Path | None,
    status: ExecutionStatus,
    *,
    reason: str = "",
    run: str = "",
) -> None:
    """Candidate 실행의 차단·시작·종료를 같은 append-only 원장에 남깁니다."""
    if experiment.candidate_bundle is None or ledger_path is None:
        return
    try:
        bundle = load_bundle(_inside(definitions, experiment.candidate_bundle))
    except (OSError, ValueError, yaml.YAMLError):
        return
    ExecutionLedger(ledger_path).append(_entry(experiment, bundle, status, reason, run))


def _entry(
    experiment: Experiment,
    bundle: CandidateBundle,
    status: ExecutionStatus,
    reason: str,
    run: str,
) -> ExecutionEntry:
    return ExecutionEntry(
        candidate_bundle=bundle.candidate_bundle,
        bundle_hash=bundle_hash(bundle),
        experiment=experiment.name,
        lane=experiment.experimental_lane or "",
        phase=experiment.phase.value if experiment.phase is not None else "",
        holdout=experiment.holdout.value,
        status=status.value,
        reason=reason,
        run=run,
    )
