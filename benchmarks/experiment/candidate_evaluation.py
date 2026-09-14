"""Candidate holdout의 paired 평가 정의와 A→B 판정 관문입니다."""

import hashlib
import json
from pathlib import Path
from typing import TYPE_CHECKING

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from benchmarks.experiment.candidate_bundle_phase import ExperimentPhase
from benchmarks.experiment.candidate_evidence import (
    decision_for,
    validate_baseline,
    validate_evidence,
)
from benchmarks.experiment.candidate_partition import load_partition, phase_cases
from benchmarks.experiment.definition import Experiment, Kind
from benchmarks.experiment.execution_ledger import ExecutionLedger, ExecutionStatus

if TYPE_CHECKING:
    from benchmarks.experiment.candidate_bundle import CandidateBundle

__all__ = ["EvaluationBinding", "evaluation_binding_hash", "evaluation_problems"]

_HEX = frozenset("0123456789abcdef")


class FrozenBaseline(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    lane: str = Field(pattern="^live$")
    run: str = Field(min_length=1)
    base_code_rev: str = Field(pattern=r"^[0-9a-f]{7,40}$")
    require_clean_descendant: bool
    runtime_binding_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    result_artifact: str = Field(pattern=r"^[A-Za-z0-9._-]+\.json$")
    definition_artifact: str = Field(pattern=r"^[A-Za-z0-9._/-]+\.yaml$")


class EvaluationCriteria(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    question: str = Field(min_length=1)
    metric: str = Field(min_length=1)
    unit: str = Field(min_length=1)
    decision: str = Field(min_length=1)
    n_min: int = Field(ge=100)
    measurable: bool
    baseline_measured: bool


class Threshold(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    metric: str = Field(min_length=1)
    operator: str = Field(pattern=r"^(eq|gte|lte)$")
    value: float
    unit: str = Field(min_length=1)
    hypothesis: bool


class EvaluationBinding(BaseModel):
    """Holdout에 들어갈 때 이미 고정돼 있어야 하는 비교·채점 정의입니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    experiment_kind: str = Field(pattern="^comparison$")
    baseline: FrozenBaseline
    criteria: EvaluationCriteria
    rubric: str = Field(min_length=1)
    rubric_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    judge: str = Field(min_length=1)
    judge_settings_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    claim_judge: str = Field(min_length=1)
    claim_judge_settings_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    grading_settings_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    live_context_lines: int = Field(gt=0)
    scale_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    claim_prompt_hashes: dict[str, str] = Field(min_length=1)
    thresholds: tuple[Threshold, ...] = Field(min_length=1)
    comparison_identity: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def require_identity(self) -> "EvaluationBinding":
        if self.comparison_identity != evaluation_binding_hash(self):
            raise ValueError("comparison identity가 평가 정의와 다릅니다")
        required = {
            "accuracy_mcnemar_p",
            "accuracy_effect",
            "safety_failures",
            "schema_failures",
            "korean_s1",
            "korean_s2",
            "content_preservation_failures",
            "latency_productive_p95_ratio",
            "token_per_correct_ratio",
            "cost_per_correct_ratio",
            "cache_read_ratio_delta",
        }
        if missing := sorted(required - {item.metric for item in self.thresholds}):
            raise ValueError(f"holdout 정량 threshold가 없습니다: {', '.join(missing)}")
        return self


def evaluation_binding_hash(binding: EvaluationBinding) -> str:
    """자기 identity를 제외한 holdout 판정 정의의 SHA-256입니다."""
    value = binding.model_dump(mode="json", exclude={"comparison_identity"})
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def evaluation_problems(
    experiment: Experiment,
    bundle: "CandidateBundle",
    ledger_path: Path,
    results: Path,
    bundle_root: Path,
) -> tuple[str, ...]:
    """Holdout 선언과 A 결과 판정이 bundle의 paired 정의를 따르는지 봅니다."""
    if experiment.phase not in {ExperimentPhase.HOLDOUT_A, ExperimentPhase.HOLDOUT_B}:
        return ()
    expected = bundle.evaluation
    problems = []
    if experiment.kind is Kind.BASELINE:
        return tuple(_baseline_definition_problems(experiment, expected, bundle_root))
    if experiment.kind is not Kind.COMPARISON:
        problems.append("holdout은 kind=comparison인 paired 비교 실험이어야 합니다")
    if experiment.baseline is None:
        problems.append("holdout은 동결된 paired baseline을 가리켜야 합니다")
    elif experiment.baseline.model_dump(
        mode="json", exclude={"code_rev"}
    ) != expected.baseline.model_dump(
        mode="json", exclude={"definition_artifact", "base_code_rev", "require_clean_descendant"}
    ):
        problems.append("holdout paired baseline이 bundle 동결값과 다릅니다")
    if experiment.criteria is None:
        problems.append("holdout은 동결된 criteria를 가져야 합니다")
    elif experiment.criteria.model_dump(mode="json") != expected.criteria.model_dump(mode="json"):
        problems.append("holdout criteria가 bundle 동결값과 다릅니다")
    if experiment.comparison_identity != expected.comparison_identity:
        problems.append("holdout rubric·judge·threshold comparison identity가 동결값과 다릅니다")
    if experiment.phase is ExperimentPhase.HOLDOUT_A:
        if experiment.baseline is None:
            return tuple(problems)
        partition = load_partition(bundle_root / bundle.dataset.partition_artifact)
        case_ids = tuple(case.case_id for case in phase_cases(partition, experiment.phase))
        baseline = expected.baseline
        problems.extend(
            validate_baseline(
                results / baseline.run / baseline.result_artifact,
                bundle_hash=_bundle_hash(bundle),
                comparison_identity=expected.comparison_identity,
                run=baseline.run,
                code_rev=experiment.baseline.code_rev,
                runtime_binding_sha256=baseline.runtime_binding_sha256,
                case_ids=case_ids,
            )
        )
    if experiment.phase is ExperimentPhase.HOLDOUT_B:
        problems.extend(_holdout_a_decision_problems(bundle, ledger_path, results, bundle_root))
    return tuple(problems)


def _baseline_definition_problems(
    experiment: Experiment, expected: EvaluationBinding, bundle_root: Path
) -> list[str]:
    baseline = expected.baseline
    try:
        frozen = Experiment.model_validate(
            yaml.safe_load((bundle_root / baseline.definition_artifact).read_text(encoding="utf-8"))
        )
    except (OSError, ValueError) as error:
        return [f"paired baseline 정의를 읽지 못했습니다: {error}"]
    if experiment != frozen:
        return ["paired baseline 실행 정의가 동결된 정규 정의와 다릅니다"]
    if experiment.name not in baseline.run:
        return ["paired baseline run 이름이 정상 runner 폴더 이름과 연결되지 않습니다"]
    return []


def _holdout_a_decision_problems(
    bundle: "CandidateBundle", ledger_path: Path, results: Path, bundle_root: Path
) -> list[str]:
    allowed = {
        ExecutionStatus.PROVISIONAL_ADOPT.value,
        ExecutionStatus.REDESIGN_REQUIRED.value,
    }
    decisions = [
        entry
        for entry in ExecutionLedger(ledger_path).entries(
            bundle.candidate_bundle, _bundle_hash(bundle)
        )
        if entry.phase == ExperimentPhase.HOLDOUT_A.value and entry.status in allowed
    ]
    if not decisions:
        return ["holdout A 판정 전에는 holdout B를 실행하지 않습니다"]
    decision = decisions[-1]
    if (
        decision.comparison_identity != bundle.evaluation.comparison_identity
        or len(decision.evidence_sha256) != 64
        or bool(set(decision.evidence_sha256) - _HEX)
        or not decision.run
    ):
        return ["holdout A 판정의 comparison identity·실행·evidence SHA가 완전하지 않습니다"]
    finished = [
        entry
        for entry in ExecutionLedger(ledger_path).entries(
            bundle.candidate_bundle, _bundle_hash(bundle)
        )
        if entry.phase == ExperimentPhase.HOLDOUT_A.value
        and entry.status == ExecutionStatus.FINISHED.value
        and not entry.reason
        and entry.run == decision.run
    ]
    if not finished:
        return ["holdout A 판정 run과 같은 성공 FINISHED 실행이 없습니다"]
    partition = load_partition(bundle_root / bundle.dataset.partition_artifact)
    case_ids = tuple(case.case_id for case in phase_cases(partition, ExperimentPhase.HOLDOUT_A))
    evidence_path = (results / decision.evidence_path).resolve()
    try:
        evidence = validate_evidence(
            evidence_path,
            results=results,
            bundle_hash=_bundle_hash(bundle),
            run=decision.run,
            case_ids=case_ids,
            evaluation=bundle.evaluation,
        )
        if hashlib.sha256(evidence_path.read_bytes()).hexdigest() != decision.evidence_sha256:
            return ["holdout A evidence 파일 SHA가 원장과 다릅니다"]
        if decision.status != decision_for(evidence, bundle.evaluation):
            return ["holdout A 판정 status가 11개 threshold 결과와 다릅니다"]
    except (OSError, ValueError) as error:
        return [f"holdout A evidence를 검증하지 못했습니다: {error}"]
    if decision.status == ExecutionStatus.REDESIGN_REQUIRED.value:
        return ["holdout A가 redesign_required여서 현재 bundle의 holdout B를 열지 않습니다"]
    return []


def _bundle_hash(bundle: "CandidateBundle") -> str:
    from benchmarks.experiment.candidate_bundle import bundle_hash

    return bundle_hash(bundle)
