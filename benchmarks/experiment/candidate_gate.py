"""Candidate bundle의 승인·순서·노출 경계입니다."""

from pathlib import Path

import yaml

from benchmarks.experiment.candidate_binding import candidate_case_ids
from benchmarks.experiment.candidate_binding import problems_of as binding_problems
from benchmarks.experiment.candidate_bundle import (
    CandidateBundle,
    ExperimentPhase,
    HoldoutPart,
    bundle_hash,
    bundle_problems,
    load_bundle,
)
from benchmarks.experiment.candidate_evaluation import evaluation_problems
from benchmarks.experiment.definition import Experiment, Kind
from benchmarks.experiment.design_review import load_review, review_problems
from benchmarks.experiment.execution_ledger import ExecutionEntry, ExecutionLedger, ExecutionStatus
from benchmarks.settings import BenchmarkSettings
from heymoa.infrastructure.policies.loading import Policies

__all__ = ["case_ids_of", "load_candidate", "problems_of", "record_execution", "reserve_holdout"]


def problems_of(
    experiment: Experiment,
    repo: Path,
    definitions: Path,
    datasets: Path,
    results: Path,
    ledger_path: Path | None,
    policies: Policies,
    settings: BenchmarkSettings,
) -> tuple[str, ...]:
    """승인·phase·lane·holdout·artifact를 결과 폴더를 열기 전에 확인합니다."""
    if experiment.candidate_bundle is None:
        return ()
    try:
        bundle_path, bundle = load_candidate(experiment, definitions)
        review = load_review(_inside(definitions, experiment.design_review or ""))
    except (OSError, ValueError, yaml.YAMLError) as error:
        return (f"candidate bundle 또는 design review를 읽지 못했습니다: {error}",)
    problems = [*bundle_problems(bundle, bundle_path.parent), *review_problems(bundle, review)]
    problems.extend(_execution_declaration_problems(experiment, bundle))
    problems.extend(
        binding_problems(
            experiment,
            bundle,
            definitions,
            datasets,
            policies,
            settings,
            bundle_path.parent,
            repo,
        )
    )
    try:
        problems.extend(
            _phase_problems(experiment, bundle, ledger_path, results, bundle_path.parent)
        )
    except (OSError, ValueError) as error:
        problems.append(f"candidate execution ledger를 읽지 못했습니다: {error}")
    return tuple(problems)


def _inside(definitions: Path, relative: str) -> Path:
    root = definitions.resolve()
    path = (definitions / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"정의 폴더 밖의 candidate 파일입니다: {relative}")
    return path


def load_candidate(experiment: Experiment, definitions: Path) -> tuple[Path, CandidateBundle]:
    """정의 폴더 안의 candidate bundle만 읽습니다."""
    path = _inside(definitions, experiment.candidate_bundle or "")
    return path, load_bundle(path)


def case_ids_of(experiment: Experiment, definitions: Path) -> tuple[str, ...]:
    """동결된 phase partition의 실제 case ID입니다."""
    path, bundle = load_candidate(experiment, definitions)
    return candidate_case_ids(experiment, bundle, path.parent)


def _execution_declaration_problems(experiment: Experiment, bundle: CandidateBundle) -> list[str]:
    lane = experiment.experimental_lane or ""
    problems = []
    if lane not in bundle.experimental_lanes:
        problems.append(f"candidate bundle에 선언하지 않은 lane입니다: {lane}")
    return problems


def _phase_problems(
    experiment: Experiment,
    bundle: CandidateBundle,
    ledger_path: Path | None,
    results: Path,
    bundle_root: Path,
) -> list[str]:
    phase = experiment.phase
    if phase is None:
        return ["candidate 실행 phase가 없습니다"]
    if phase is ExperimentPhase.DESIGN_REVIEW:
        return ["design_review 단계에서는 실험을 실행하지 않습니다"]
    if ledger_path is None:
        return ["candidate 실행의 단일 execution ledger가 없습니다"]
    finished = _finished_phases(bundle, ledger_path)
    consumed = _consumed_phases(bundle, ledger_path)
    return [
        *_sequence_problems(experiment, phase, finished),
        *_holdout_problems(experiment, phase, consumed),
        *evaluation_problems(experiment, bundle, ledger_path, results, bundle_root),
    ]


def _finished_phases(bundle: CandidateBundle, ledger_path: Path) -> set[str]:
    return {
        entry.phase
        for entry in ExecutionLedger(ledger_path).entries(
            bundle.candidate_bundle, bundle_hash(bundle)
        )
        if entry.status == ExecutionStatus.FINISHED.value and not entry.reason
    }


def _consumed_phases(bundle: CandidateBundle, ledger_path: Path) -> set[str]:
    consumed = {
        ExecutionStatus.RESERVED.value,
        ExecutionStatus.STARTED.value,
        ExecutionStatus.FINISHED.value,
        ExecutionStatus.FAILED.value,
    }
    return {
        entry.phase
        for entry in ExecutionLedger(ledger_path).entries(
            bundle.candidate_bundle, bundle_hash(bundle)
        )
        if entry.status in consumed
    }


def _sequence_problems(
    experiment: Experiment, phase: ExperimentPhase, finished: set[str]
) -> list[str]:
    if experiment.kind is Kind.BASELINE:
        return []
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
    experiment: Experiment, phase: ExperimentPhase, consumed: set[str]
) -> list[str]:
    if experiment.kind is Kind.BASELINE:
        return (
            []
            if experiment.holdout is HoldoutPart.NONE
            else ["paired baseline은 holdout을 소진하지 않습니다"]
        )
    expected = {
        ExperimentPhase.HOLDOUT_A: HoldoutPart.A,
        ExperimentPhase.HOLDOUT_B: HoldoutPart.B,
    }.get(phase, HoldoutPart.NONE)
    problems = []
    if experiment.holdout is not expected:
        problems.append(f"{phase.value}의 holdout은 {expected.value}이어야 합니다")
    if phase in {ExperimentPhase.HOLDOUT_A, ExperimentPhase.HOLDOUT_B} and phase.value in consumed:
        problems.append(f"{phase.value}는 같은 bundle hash에서 이미 소진했습니다")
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
    except (OSError, ValueError, yaml.YAMLError) as error:
        ExecutionLedger(ledger_path).append(
            ExecutionEntry(
                candidate_bundle=experiment.candidate_bundle,
                bundle_hash="unresolved",
                experiment=experiment.name,
                lane=experiment.experimental_lane or "",
                phase=experiment.phase.value if experiment.phase is not None else "",
                holdout=experiment.holdout.value,
                status=status.value,
                reason=reason or f"bundle을 읽지 못했습니다: {error}",
                run=run,
            )
        )
        return
    ExecutionLedger(ledger_path).append(_entry(experiment, bundle, status, reason, run))


def reserve_holdout(experiment: Experiment, definitions: Path, ledger_path: Path | None) -> bool:
    """holdout이면 본문 접근 전에 같은 hash의 단일 소비권을 잡습니다."""
    if (
        experiment.kind is Kind.BASELINE
        or experiment.candidate_bundle is None
        or experiment.phase
        not in {
            ExperimentPhase.HOLDOUT_A,
            ExperimentPhase.HOLDOUT_B,
        }
    ):
        return False
    if ledger_path is None:
        raise ValueError("candidate 실행의 단일 execution ledger가 없습니다")
    bundle = load_candidate(experiment, definitions)[1]
    entry = _entry(experiment, bundle, ExecutionStatus.RESERVED, "", "")
    ExecutionLedger(ledger_path).reserve(entry)
    return True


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
        phase=(
            f"baseline_{experiment.phase.value}"
            if experiment.kind is Kind.BASELINE and experiment.phase is not None
            else experiment.phase.value
            if experiment.phase is not None
            else ""
        ),
        holdout=experiment.holdout.value,
        status=status.value,
        reason=reason,
        run=run,
    )
