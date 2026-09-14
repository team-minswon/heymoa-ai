"""Candidate holdout의 paired 결과와 판정 근거를 검증합니다."""

import hashlib
import json
import math
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

if TYPE_CHECKING:
    from benchmarks.experiment.candidate_evaluation import EvaluationBinding

__all__ = [
    "CandidateEvidence",
    "CandidateGradingArtifact",
    "CandidateMeasurements",
    "CandidateRunBinding",
    "CaseMeasurement",
    "MetricValues",
    "PairedBaselineArtifact",
    "decision_for",
    "load_evidence",
    "validate_baseline",
    "validate_evidence",
    "write_candidate_grading",
    "write_candidate_evidence",
    "write_candidate_measurements",
    "write_paired_baseline",
]

_HEX = r"^[0-9a-f]{64}$"
_RESULT_ARTIFACTS = {
    "candidate-grading.json",
    "candidate-measurements.json",
    "claims.jsonl",
    "grades.jsonl",
    "grading.json",
    "manifest.json",
    "records.jsonl",
    "rule-checks.jsonl",
}
_GRADING_ARTIFACTS = _RESULT_ARTIFACTS - {
    "candidate-grading.json",
    "candidate-measurements.json",
}


class CaseResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    case_id: str = Field(min_length=1)
    sha256: str = Field(pattern=_HEX)
    ok: bool


class CandidateRunBinding(BaseModel):
    """Runner manifest에서 grading이 신뢰하는 phase별 승인값입니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    bundle_hash: str = Field(pattern=_HEX)
    comparison_identity: str = Field(pattern=_HEX)
    phase: str = Field(min_length=1)
    runtime_binding_sha256: str = Field(pattern=_HEX)
    case_ids: tuple[str, ...] = Field(min_length=1)
    expectation_sha256: dict[str, str]
    rubric: str = Field(min_length=1)
    rubric_sha256: str = Field(pattern=_HEX)
    judge: str = Field(min_length=1)
    judge_settings_sha256: str = Field(pattern=_HEX)

    @model_validator(mode="after")
    def require_case_hashes(self) -> "CandidateRunBinding":
        if set(self.expectation_sha256) != set(self.case_ids):
            raise ValueError("candidate run binding의 case와 expectation SHA가 다릅니다")
        if len(self.case_ids) != len(set(self.case_ids)):
            raise ValueError("candidate run binding의 case ID가 겹칩니다")
        if any(not _is_sha(value) for value in self.expectation_sha256.values()):
            raise ValueError("candidate run binding의 expectation SHA가 올바르지 않습니다")
        return self


class CandidateGradingArtifact(BaseModel):
    """채점이 실제로 소비한 binding과 산출 bytes의 영수증입니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: int = Field(ge=1)
    binding: CandidateRunBinding
    artifact_sha256: dict[str, str]

    @model_validator(mode="after")
    def require_artifacts(self) -> "CandidateGradingArtifact":
        if set(self.artifact_sha256) != _GRADING_ARTIFACTS:
            raise ValueError("candidate grading 결과 artifact 목록이 완전하지 않습니다")
        if any(not _is_sha(value) for value in self.artifact_sha256.values()):
            raise ValueError("candidate grading 결과 artifact SHA가 올바르지 않습니다")
        return self


class PairedBaselineArtifact(BaseModel):
    """Holdout과 같은 case를 끝까지 돈 기준선 결과의 영수증입니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: int = Field(ge=1)
    bundle_hash: str = Field(pattern=_HEX)
    comparison_identity: str = Field(pattern=_HEX)
    run: str = Field(min_length=1)
    code_rev: str = Field(pattern=r"^[0-9a-f]{7,40}$")
    runtime_binding_sha256: str = Field(pattern=_HEX)
    phase: Literal["holdout_a"]
    cases: tuple[CaseResult, ...] = Field(min_length=100)

    @model_validator(mode="after")
    def require_unique_successes(self) -> "PairedBaselineArtifact":
        ids = [case.case_id for case in self.cases]
        if len(ids) != len(set(ids)):
            raise ValueError("paired baseline case ID가 겹칩니다")
        if not all(case.ok for case in self.cases):
            raise ValueError("paired baseline의 모든 case가 성공해야 합니다")
        return self


class MetricValues(BaseModel):
    """사전등록한 11개 gate의 실제 측정값입니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    accuracy_mcnemar_p: float
    accuracy_effect: float
    safety_failures: float
    schema_failures: float
    korean_s1: float
    korean_s2: float
    content_preservation_failures: float
    latency_productive_p95_ratio: float
    token_per_correct_ratio: float
    cost_per_correct_ratio: float
    cache_read_ratio_delta: float


class CaseMeasurement(BaseModel):
    """Metric 집계 전의 case별 paired 관측값입니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    case_id: str = Field(min_length=1)
    baseline_correct: bool
    candidate_correct: bool
    safety_failures: int = Field(ge=0)
    schema_failures: int = Field(ge=0)
    korean_s1: int = Field(ge=0)
    korean_s2: int = Field(ge=0)
    content_preservation_failures: int = Field(ge=0)
    baseline_productive_latency_ms: float = Field(gt=0, allow_inf_nan=False)
    candidate_productive_latency_ms: float = Field(gt=0, allow_inf_nan=False)
    baseline_input_tokens: int = Field(gt=0)
    candidate_input_tokens: int = Field(gt=0)
    baseline_actual_cost_usd: float = Field(ge=0, allow_inf_nan=False)
    candidate_actual_cost_usd: float = Field(ge=0, allow_inf_nan=False)
    baseline_cache_read_tokens: int = Field(ge=0)
    candidate_cache_read_tokens: int = Field(ge=0)


class CandidateMeasurements(BaseModel):
    """결과·채점·usage 계측기가 남긴 case별 원시 관측 artifact입니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: int = Field(ge=1)
    bundle_hash: str = Field(pattern=_HEX)
    comparison_identity: str = Field(pattern=_HEX)
    baseline_run: str = Field(min_length=1)
    candidate_run: str = Field(min_length=1)
    baseline_artifact_sha256: str = Field(pattern=_HEX)
    candidate_grading_sha256: str = Field(pattern=_HEX)
    rubric_sha256: str = Field(pattern=_HEX)
    judge_settings_sha256: str = Field(pattern=_HEX)
    cases: tuple[CaseMeasurement, ...] = Field(min_length=100)

    @model_validator(mode="after")
    def require_unique_cases(self) -> "CandidateMeasurements":
        ids = [case.case_id for case in self.cases]
        if len(ids) != len(set(ids)):
            raise ValueError("candidate measurement case ID가 겹칩니다")
        return self


class ThresholdResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    metric: str = Field(min_length=1)
    operator: Literal["eq", "gte", "lte"]
    target: float
    actual: float
    passed: bool


class CandidateEvidence(BaseModel):
    """채점 산출과 threshold 판정을 같은 실행에 묶은 정규 JSON입니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: int = Field(ge=1)
    bundle_hash: str = Field(pattern=_HEX)
    comparison_identity: str = Field(pattern=_HEX)
    run: str = Field(min_length=1)
    phase: Literal["holdout_a"]
    case_ids: tuple[str, ...] = Field(min_length=100)
    rubric: str = Field(min_length=1)
    rubric_sha256: str = Field(pattern=_HEX)
    judge: str = Field(min_length=1)
    judge_settings_sha256: str = Field(pattern=_HEX)
    artifact_sha256: dict[str, str]
    metrics: MetricValues
    thresholds: tuple[ThresholdResult, ...]

    @model_validator(mode="after")
    def require_unique_cases_and_artifacts(self) -> "CandidateEvidence":
        if len(self.case_ids) != len(set(self.case_ids)):
            raise ValueError("candidate evidence case ID가 겹칩니다")
        if set(self.artifact_sha256) != _RESULT_ARTIFACTS:
            raise ValueError("candidate evidence의 결과 artifact 목록이 완전하지 않습니다")
        if any(not _is_sha(value) for value in self.artifact_sha256.values()):
            raise ValueError("candidate evidence 결과 artifact SHA가 올바르지 않습니다")
        return self


def load_evidence(path: Path) -> CandidateEvidence:
    """정규 JSON evidence를 읽습니다."""
    return CandidateEvidence.model_validate_json(path.read_text(encoding="utf-8"))


def decision_for(evidence: CandidateEvidence, evaluation: "EvaluationBinding") -> str:
    """실제 측정값에 11개 threshold를 적용해 허용된 A 판정을 냅니다."""
    actual = evidence.metrics.model_dump()
    calculated = tuple(
        ThresholdResult(
            metric=threshold.metric,
            operator=threshold.operator,
            target=threshold.value,
            actual=actual[threshold.metric],
            passed=_passes(threshold.operator, actual[threshold.metric], threshold.value),
        )
        for threshold in evaluation.thresholds
    )
    if evidence.thresholds != calculated:
        raise ValueError("evidence threshold 판정이 실제 metric 계산과 다릅니다")
    return "provisional_adopt" if all(item.passed for item in calculated) else "redesign_required"


def validate_evidence(
    path: Path,
    *,
    results: Path,
    bundle_hash: str,
    run: str,
    case_ids: tuple[str, ...],
    evaluation: "EvaluationBinding",
) -> CandidateEvidence:
    """Evidence 경로·본문·결과 bytes와 승인된 비교 정의를 대조합니다."""
    root = results.resolve()
    resolved = path.resolve()
    if not resolved.is_relative_to(root) or resolved.suffix != ".json" or not resolved.is_file():
        raise ValueError("holdout A evidence는 허용된 results 디렉터리의 JSON이어야 합니다")
    evidence = load_evidence(resolved)
    expected = (
        evidence.bundle_hash == bundle_hash
        and evidence.comparison_identity == evaluation.comparison_identity
        and evidence.run == run
        and evidence.case_ids == case_ids
        and evidence.rubric == evaluation.rubric
        and evidence.rubric_sha256 == evaluation.rubric_sha256
        and evidence.judge == evaluation.judge
        and evidence.judge_settings_sha256 == evaluation.judge_settings_sha256
    )
    if not expected:
        raise ValueError("holdout A evidence의 bundle·run·case·judge·rubric binding이 다릅니다")
    run_folder = (results / run).resolve()
    if resolved.parent != run_folder:
        raise ValueError("holdout A evidence가 판정 대상 run 폴더에 있지 않습니다")
    for relative, digest in evidence.artifact_sha256.items():
        artifact = run_folder / relative
        if not artifact.is_file() or _sha(artifact) != digest:
            raise ValueError(f"holdout A 결과 artifact SHA가 다릅니다: {relative}")
    grading = CandidateGradingArtifact.model_validate_json(
        (run_folder / "candidate-grading.json").read_text(encoding="utf-8")
    )
    if (
        grading.binding.bundle_hash != bundle_hash
        or grading.binding.comparison_identity != evaluation.comparison_identity
        or grading.binding.case_ids != case_ids
    ):
        raise ValueError("candidate grading artifact의 실행 binding이 evidence와 다릅니다")
    for relative, digest in grading.artifact_sha256.items():
        if _sha(run_folder / relative) != digest:
            raise ValueError(f"candidate grading이 소비한 artifact SHA가 다릅니다: {relative}")
    if (
        grading.binding.phase != "holdout_a"
        or grading.binding.rubric != evaluation.rubric
        or grading.binding.rubric_sha256 != evaluation.rubric_sha256
        or grading.binding.judge != evaluation.judge
        or grading.binding.judge_settings_sha256 != evaluation.judge_settings_sha256
    ):
        raise ValueError("candidate grading artifact의 phase·judge·rubric binding이 다릅니다")
    from benchmarks.experiment.manifest import ExperimentRecord

    record = ExperimentRecord.read(run_folder)
    if (
        not record.ok
        or record.candidate_binding != grading.binding.model_dump(mode="json")
        or record.runtime_binding_sha256 != grading.binding.runtime_binding_sha256
    ):
        raise ValueError("candidate manifest가 성공 결과·grading binding과 다릅니다")
    calculated = _metrics_from_artifact(run_folder, case_ids, evaluation)
    if evidence.metrics != calculated:
        raise ValueError("candidate evidence metric이 원시 결과·grading·usage 계산과 다릅니다")
    decision_for(evidence, evaluation)
    return evidence


def write_candidate_grading(folder: Path, binding: CandidateRunBinding) -> Path:
    """채점 완료 시 소비한 binding과 결과 bytes를 정규 JSON으로 남깁니다."""
    artifact = CandidateGradingArtifact(
        schema_version=1,
        binding=binding,
        artifact_sha256={name: _sha(folder / name) for name in sorted(_GRADING_ARTIFACTS)},
    )
    path = folder / "candidate-grading.json"
    path.write_text(
        json.dumps(artifact.model_dump(mode="json"), ensure_ascii=False, indent=2, sort_keys=True)
        + "\n",
        encoding="utf-8",
    )
    return path


def write_candidate_evidence(
    folder: Path,
    *,
    bundle_hash: str,
    case_ids: tuple[str, ...],
    evaluation: "EvaluationBinding",
) -> Path:
    """실제 채점 artifact와 11개 측정값을 판정 가능한 evidence로 씁니다."""
    metrics = _metrics_from_artifact(folder, case_ids, evaluation)
    values = metrics.model_dump()
    thresholds = tuple(
        ThresholdResult(
            metric=threshold.metric,
            operator=threshold.operator,
            target=threshold.value,
            actual=values[threshold.metric],
            passed=_passes(threshold.operator, values[threshold.metric], threshold.value),
        )
        for threshold in evaluation.thresholds
    )
    evidence = CandidateEvidence(
        schema_version=1,
        bundle_hash=bundle_hash,
        comparison_identity=evaluation.comparison_identity,
        run=folder.name,
        phase="holdout_a",
        case_ids=case_ids,
        rubric=evaluation.rubric,
        rubric_sha256=evaluation.rubric_sha256,
        judge=evaluation.judge,
        judge_settings_sha256=evaluation.judge_settings_sha256,
        artifact_sha256={name: _sha(folder / name) for name in sorted(_RESULT_ARTIFACTS)},
        metrics=metrics,
        thresholds=thresholds,
    )
    path = folder / "candidate-evidence.json"
    path.write_text(
        json.dumps(evidence.model_dump(mode="json"), ensure_ascii=False, indent=2, sort_keys=True)
        + "\n",
        encoding="utf-8",
    )
    return path


def write_candidate_measurements(folder: Path, artifact: CandidateMeasurements) -> Path:
    """계측기가 만든 case별 원시 관측을 정규 JSON으로 남깁니다."""
    path = folder / "candidate-measurements.json"
    path.write_text(
        json.dumps(artifact.model_dump(mode="json"), ensure_ascii=False, indent=2, sort_keys=True)
        + "\n",
        encoding="utf-8",
    )
    return path


def write_paired_baseline(
    folder: Path,
    *,
    bundle_hash: str,
    comparison_identity: str,
    runtime_binding_sha256: str,
    case_ids: tuple[str, ...],
) -> Path:
    """완결된 기준선 records를 case별 bytes SHA 영수증으로 고정합니다."""
    from benchmarks.experiment.manifest import ExperimentRecord

    record = ExperimentRecord.read(folder)
    rows = [
        json.loads(line)
        for line in (folder / "records.jsonl").read_text(encoding="utf-8").splitlines()
        if line
    ]
    by_case = {str(row.get("case_id")): row for row in rows}
    if not record.ok or tuple(by_case) != case_ids or len(rows) != len(by_case):
        raise ValueError("paired baseline은 동결된 case를 모두 한 번씩 성공해야 합니다")
    artifact = PairedBaselineArtifact(
        schema_version=1,
        bundle_hash=bundle_hash,
        comparison_identity=comparison_identity,
        run=folder.name,
        code_rev=record.code_rev,
        runtime_binding_sha256=runtime_binding_sha256,
        phase="holdout_a",
        cases=tuple(
            CaseResult(case_id=case_id, sha256=_json_sha(by_case[case_id]), ok=True)
            for case_id in case_ids
            if by_case[case_id].get("ok") is True
        ),
    )
    path = folder / "paired-baseline.json"
    path.write_text(
        json.dumps(artifact.model_dump(mode="json"), ensure_ascii=False, indent=2, sort_keys=True)
        + "\n",
        encoding="utf-8",
    )
    return path


def validate_baseline(
    path: Path,
    *,
    bundle_hash: str,
    comparison_identity: str,
    run: str,
    code_rev: str,
    runtime_binding_sha256: str,
    case_ids: tuple[str, ...],
) -> tuple[str, ...]:
    """기준선 영수증과 실제 records의 case별 성공 bytes를 대조합니다."""
    try:
        artifact = PairedBaselineArtifact.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        return (f"paired baseline artifact를 읽지 못했습니다: {error}",)
    expected = (
        artifact.bundle_hash == bundle_hash
        and artifact.comparison_identity == comparison_identity
        and artifact.run == run
        and artifact.code_rev == code_rev
        and artifact.runtime_binding_sha256 == runtime_binding_sha256
        and tuple(case.case_id for case in artifact.cases) == case_ids
    )
    if not expected:
        return ("paired baseline의 bundle·runtime·comparison·case binding이 다릅니다",)
    records = path.parent / "records.jsonl"
    try:
        from benchmarks.experiment.manifest import ExperimentRecord

        record = ExperimentRecord.read(path.parent)
        rows = [
            json.loads(line) for line in records.read_text(encoding="utf-8").splitlines() if line
        ]
    except (OSError, ValueError) as error:
        return (f"paired baseline records를 읽지 못했습니다: {error}",)
    if (
        not record.ok
        or record.code_rev != code_rev
        or record.runtime_binding_sha256 != runtime_binding_sha256
        or record.expected != len(case_ids)
    ):
        return ("paired baseline manifest가 성공·code revision·runtime binding과 다릅니다",)
    by_case = {str(row.get("case_id")): row for row in rows}
    if len(rows) != len(by_case) or tuple(by_case) != case_ids:
        return ("paired baseline records가 동결된 111개 case와 정확히 일치하지 않습니다",)
    for case in artifact.cases:
        row = by_case[case.case_id]
        if row.get("ok") is not True or _json_sha(row) != case.sha256:
            return (f"paired baseline case 결과가 성공 bytes SHA와 다릅니다: {case.case_id}",)
    return ()


def _passes(operator: str, actual: float, target: float) -> bool:
    if operator == "eq":
        return actual == target
    if operator == "gte":
        return actual >= target
    return actual <= target


def _metrics_from_artifact(
    folder: Path, case_ids: tuple[str, ...], evaluation: "EvaluationBinding"
) -> MetricValues:
    path = folder / "candidate-measurements.json"
    try:
        measured = CandidateMeasurements.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(f"case별 원시 metric artifact를 검증하지 못했습니다: {error}") from error
    baseline_path = folder.parent / evaluation.baseline.run / evaluation.baseline.result_artifact
    grading = CandidateGradingArtifact.model_validate_json(
        (folder / "candidate-grading.json").read_text(encoding="utf-8")
    )
    expected = (
        measured.bundle_hash == grading.binding.bundle_hash
        and measured.comparison_identity == evaluation.comparison_identity
        and measured.baseline_run == evaluation.baseline.run
        and measured.candidate_run == folder.name
        and measured.baseline_artifact_sha256 == _sha(baseline_path)
        and measured.candidate_grading_sha256 == _sha(folder / "candidate-grading.json")
        and measured.rubric_sha256 == evaluation.rubric_sha256
        and measured.judge_settings_sha256 == evaluation.judge_settings_sha256
        and tuple(case.case_id for case in measured.cases) == case_ids
    )
    if not expected:
        raise ValueError("원시 metric의 baseline·candidate·case·judge·rubric binding이 다릅니다")
    baseline_problems = validate_baseline(
        baseline_path,
        bundle_hash=measured.bundle_hash,
        comparison_identity=evaluation.comparison_identity,
        run=evaluation.baseline.run,
        code_rev=evaluation.baseline.code_rev,
        runtime_binding_sha256=evaluation.baseline.runtime_binding_sha256,
        case_ids=case_ids,
    )
    if baseline_problems:
        raise ValueError(
            f"원시 metric의 paired baseline이 유효하지 않습니다: {baseline_problems[0]}"
        )
    cases = measured.cases
    candidate_only = sum(case.candidate_correct and not case.baseline_correct for case in cases)
    baseline_only = sum(case.baseline_correct and not case.candidate_correct for case in cases)
    discordant = candidate_only + baseline_only
    if discordant == 0:
        raise ValueError("McNemar metric을 계산할 discordant pair가 없습니다")
    baseline_correct = sum(case.baseline_correct for case in cases)
    candidate_correct = sum(case.candidate_correct for case in cases)
    baseline_cost = sum(case.baseline_actual_cost_usd for case in cases)
    candidate_cost = sum(case.candidate_actual_cost_usd for case in cases)
    baseline_tokens = sum(case.baseline_input_tokens for case in cases)
    candidate_tokens = sum(case.candidate_input_tokens for case in cases)
    baseline_inputs = sum(case.baseline_input_tokens for case in cases)
    candidate_inputs = sum(case.candidate_input_tokens for case in cases)
    if min(baseline_correct, candidate_correct, baseline_cost, baseline_tokens) <= 0:
        raise ValueError(
            "correctness·token·cost 비율의 기준 분모가 없어 metric을 계산하지 않습니다"
        )
    return MetricValues(
        accuracy_mcnemar_p=_binomial_survival(candidate_only, discordant, 0.5),
        accuracy_effect=(candidate_only - baseline_only) / len(cases),
        safety_failures=float(sum(case.safety_failures for case in cases)),
        schema_failures=float(sum(case.schema_failures for case in cases)),
        korean_s1=float(sum(case.korean_s1 for case in cases)),
        korean_s2=float(max(case.korean_s2 for case in cases)),
        content_preservation_failures=float(
            sum(case.content_preservation_failures for case in cases)
        ),
        latency_productive_p95_ratio=_p95([case.candidate_productive_latency_ms for case in cases])
        / _p95([case.baseline_productive_latency_ms for case in cases]),
        token_per_correct_ratio=(candidate_tokens / candidate_correct)
        / (baseline_tokens / baseline_correct),
        cost_per_correct_ratio=(candidate_cost / candidate_correct)
        / (baseline_cost / baseline_correct),
        cache_read_ratio_delta=(
            sum(case.candidate_cache_read_tokens for case in cases) / candidate_inputs
        )
        - (sum(case.baseline_cache_read_tokens for case in cases) / baseline_inputs),
    )


def _binomial_survival(at_least: int, trials: int, probability: float) -> float:
    return sum(
        math.comb(trials, successes)
        * probability**successes
        * (1 - probability) ** (trials - successes)
        for successes in range(at_least, trials + 1)
    )


def _p95(values: list[float]) -> float:
    return sorted(values)[math.ceil(len(values) * 0.95) - 1]


def _json_sha(value: object) -> str:
    body = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode()).hexdigest()


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _is_sha(value: str) -> bool:
    return len(value) == 64 and not set(value) - set("0123456789abcdef")
