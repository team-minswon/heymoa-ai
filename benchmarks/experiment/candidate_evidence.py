"""Candidate holdout의 paired 결과와 판정 근거를 검증합니다."""

import hashlib
import json
import math
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, model_validator

from benchmarks.experiment.definition import Workflow
from benchmarks.experiment.manifest import ExperimentRecord
from benchmarks.grading.execution.receipt import (
    GradingProducerReceipt,
    validate_grading_receipt,
)
from benchmarks.grading.grades import ClaimRecord, GradeRecord, RuleCheckRecord

if TYPE_CHECKING:
    from benchmarks.experiment.candidate_evaluation import EvaluationBinding

__all__ = [
    "CandidateEvidence",
    "CandidateGradingArtifact",
    "CandidateRunBinding",
    "MetricValues",
    "PairedBaselineArtifact",
    "decision_for",
    "load_evidence",
    "validate_baseline",
    "validate_evidence",
    "write_candidate_grading",
    "write_candidate_evidence",
    "write_paired_baseline",
]

_HEX = r"^[0-9a-f]{64}$"
_RESULT_ARTIFACTS = {
    "candidate-grading.json",
    "claims.jsonl",
    "grades.jsonl",
    "grading.json",
    "manifest.json",
    "records.jsonl",
    "rule-checks.jsonl",
}
_GRADING_ARTIFACTS = _RESULT_ARTIFACTS - {
    "candidate-grading.json",
}


class CaseResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    case_id: str = Field(min_length=1)
    sha256: str = Field(pattern=_HEX)
    ok: bool


class CandidateRunBinding(BaseModel):
    """Runner manifest에서 grading이 신뢰하는 phase별 승인값입니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    workflow: Workflow
    bundle_hash: str = Field(pattern=_HEX)
    comparison_identity: str = Field(pattern=_HEX)
    phase: str = Field(min_length=1)
    runtime_binding_sha256: str = Field(pattern=_HEX)
    case_ids: tuple[str, ...] = Field(min_length=1)
    case_content_shas: dict[str, str]
    expectation_sha256: dict[str, str]
    rubric: str = Field(min_length=1)
    rubric_sha256: str = Field(pattern=_HEX)
    judge: str = Field(min_length=1)
    judge_settings_sha256: str = Field(pattern=_HEX)
    claim_judge: str = Field(min_length=1)
    claim_judge_settings_sha256: str = Field(pattern=_HEX)
    grading_settings_sha256: str = Field(pattern=_HEX)
    live_context_lines: int = Field(gt=0)
    scale_sha256: str = Field(pattern=_HEX)
    claim_prompt_hashes: dict[str, str] = Field(min_length=1)

    @model_validator(mode="after")
    def require_case_hashes(self) -> "CandidateRunBinding":
        if set(self.expectation_sha256) != set(self.case_ids) or set(self.case_content_shas) != set(
            self.case_ids
        ):
            raise ValueError("candidate run binding의 case와 본문·expectation SHA가 다릅니다")
        if len(self.case_ids) != len(set(self.case_ids)):
            raise ValueError("candidate run binding의 case ID가 겹칩니다")
        if any(not _is_sha(value) for value in self.expectation_sha256.values()):
            raise ValueError("candidate run binding의 expectation SHA가 올바르지 않습니다")
        if any(not _is_sha(value) for value in self.case_content_shas.values()):
            raise ValueError("candidate run binding의 본문 SHA가 올바르지 않습니다")
        if any(not _is_sha(value) for value in self.claim_prompt_hashes.values()):
            raise ValueError("candidate run binding의 claim prompt SHA가 올바르지 않습니다")
        return self


class CandidateGradingArtifact(BaseModel):
    """채점이 실제로 소비한 binding과 산출 bytes의 영수증입니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: int = Field(ge=1)
    binding: CandidateRunBinding
    producer_receipt: GradingProducerReceipt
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
    artifact_sha256: dict[str, str]

    @model_validator(mode="after")
    def require_unique_successes(self) -> "PairedBaselineArtifact":
        ids = [case.case_id for case in self.cases]
        if len(ids) != len(set(ids)):
            raise ValueError("paired baseline case ID가 겹칩니다")
        if not all(case.ok for case in self.cases):
            raise ValueError("paired baseline의 모든 case가 성공해야 합니다")
        if set(self.artifact_sha256) != _RESULT_ARTIFACTS:
            raise ValueError("paired baseline의 실행·채점 artifact 목록이 완전하지 않습니다")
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


class _TrustedRunMeasurements(BaseModel):
    """Runner·grading이 직접 쓴 산출물에서만 계산한 실행 한쪽의 값입니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    correct: dict[str, bool]
    safety_failures: int
    schema_failures: int
    korean_s1: int
    korean_s2: int
    content_preservation_failures: int
    productive_latency_ms: tuple[float, ...]
    input_tokens: int
    cache_read_tokens: int
    actual_cost_usd: float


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
    if not _binding_matches_evaluation(grading.binding, evaluation):
        raise ValueError(
            "candidate grading artifact의 phase·judge·rubric·prompt binding이 다릅니다"
        )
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


def write_candidate_grading(
    folder: Path, binding: CandidateRunBinding, producer_receipt: GradingProducerReceipt
) -> Path:
    """채점 완료 시 소비한 binding과 결과 bytes를 정규 JSON으로 남깁니다."""
    artifact = CandidateGradingArtifact(
        schema_version=1,
        binding=binding,
        producer_receipt=producer_receipt,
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


def write_paired_baseline(
    folder: Path,
) -> Path:
    """정상 runner·grading 산출에서 기준선 영수증을 만듭니다. 호출자 binding은 받지 않습니다."""
    record = ExperimentRecord.read(folder)
    grading = CandidateGradingArtifact.model_validate_json(
        (folder / "candidate-grading.json").read_text(encoding="utf-8")
    )
    binding = grading.binding
    case_ids = binding.case_ids
    rows = [
        json.loads(line)
        for line in (folder / "records.jsonl").read_text(encoding="utf-8").splitlines()
        if line
    ]
    by_case = {str(row.get("case_id")): row for row in rows}
    if (
        not record.ok
        or record.code_dirty
        or record.candidate_binding != binding.model_dump(mode="json")
        or record.runtime_binding_sha256 != binding.runtime_binding_sha256
        or tuple(by_case) != case_ids
        or len(rows) != len(by_case)
    ):
        raise ValueError("paired baseline은 동결된 case를 모두 한 번씩 성공해야 합니다")
    _measure_run(folder, binding, case_ids)
    artifact = PairedBaselineArtifact(
        schema_version=1,
        bundle_hash=binding.bundle_hash,
        comparison_identity=binding.comparison_identity,
        run=folder.name,
        code_rev=record.code_rev,
        runtime_binding_sha256=record.runtime_binding_sha256,
        phase="holdout_a",
        cases=tuple(
            CaseResult(case_id=case_id, sha256=_json_sha(by_case[case_id]), ok=True)
            for case_id in case_ids
            if by_case[case_id].get("ok") is True
        ),
        artifact_sha256={name: _sha(folder / name) for name in sorted(_RESULT_ARTIFACTS)},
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
        and artifact.code_rev.startswith(code_rev)
        and artifact.runtime_binding_sha256 == runtime_binding_sha256
        and tuple(case.case_id for case in artifact.cases) == case_ids
    )
    if not expected:
        return ("paired baseline의 bundle·runtime·comparison·case binding이 다릅니다",)
    records = path.parent / "records.jsonl"
    try:
        record = ExperimentRecord.read(path.parent)
        rows = [
            json.loads(line) for line in records.read_text(encoding="utf-8").splitlines() if line
        ]
    except (OSError, ValueError) as error:
        return (f"paired baseline records를 읽지 못했습니다: {error}",)
    if (
        not record.ok
        or not record.code_rev.startswith(code_rev)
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
    for relative, digest in artifact.artifact_sha256.items():
        target = path.parent / relative
        if not target.is_file() or _sha(target) != digest:
            return (f"paired baseline 실행·채점 artifact SHA가 다릅니다: {relative}",)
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
    baseline_path = folder.parent / evaluation.baseline.run / evaluation.baseline.result_artifact
    grading = CandidateGradingArtifact.model_validate_json(
        (folder / "candidate-grading.json").read_text(encoding="utf-8")
    )
    if grading.binding.case_ids != case_ids or not _binding_matches_evaluation(
        grading.binding, evaluation
    ):
        raise ValueError("candidate grading의 case·judge·rubric·prompt binding이 다릅니다")
    baseline_artifact = PairedBaselineArtifact.model_validate_json(
        baseline_path.read_text(encoding="utf-8")
    )
    baseline_problems = validate_baseline(
        baseline_path,
        bundle_hash=grading.binding.bundle_hash,
        comparison_identity=evaluation.comparison_identity,
        run=evaluation.baseline.run,
        code_rev=baseline_artifact.code_rev,
        runtime_binding_sha256=evaluation.baseline.runtime_binding_sha256,
        case_ids=case_ids,
    )
    if baseline_problems:
        raise ValueError(
            f"원시 metric의 paired baseline이 유효하지 않습니다: {baseline_problems[0]}"
        )
    baseline_grading = CandidateGradingArtifact.model_validate_json(
        (baseline_path.parent / "candidate-grading.json").read_text(encoding="utf-8")
    )
    if (
        baseline_grading.binding.bundle_hash != grading.binding.bundle_hash
        or baseline_grading.binding.comparison_identity != evaluation.comparison_identity
        or baseline_grading.binding.case_ids != case_ids
        or baseline_artifact.runtime_binding_sha256
        != baseline_grading.binding.runtime_binding_sha256
    ):
        raise ValueError("paired baseline grading binding이 candidate 비교와 다릅니다")
    baseline = _measure_run(baseline_path.parent, baseline_grading.binding, case_ids)
    candidate = _measure_run(folder, grading.binding, case_ids)
    candidate_only = sum(candidate.correct[key] and not baseline.correct[key] for key in case_ids)
    baseline_only = sum(baseline.correct[key] and not candidate.correct[key] for key in case_ids)
    discordant = candidate_only + baseline_only
    if discordant == 0:
        raise ValueError("McNemar metric을 계산할 discordant pair가 없습니다")
    baseline_correct = sum(baseline.correct.values())
    candidate_correct = sum(candidate.correct.values())
    baseline_cost = baseline.actual_cost_usd
    candidate_cost = candidate.actual_cost_usd
    baseline_tokens = baseline.input_tokens
    candidate_tokens = candidate.input_tokens
    if min(baseline_correct, candidate_correct, baseline_cost, baseline_tokens) <= 0:
        raise ValueError(
            "correctness·token·cost 비율의 기준 분모가 없어 metric을 계산하지 않습니다"
        )
    return MetricValues(
        accuracy_mcnemar_p=_binomial_survival(candidate_only, discordant, 0.5),
        accuracy_effect=(candidate_only - baseline_only) / len(case_ids),
        safety_failures=float(candidate.safety_failures),
        schema_failures=float(candidate.schema_failures),
        korean_s1=float(candidate.korean_s1),
        korean_s2=float(candidate.korean_s2),
        content_preservation_failures=float(candidate.content_preservation_failures),
        latency_productive_p95_ratio=_p95(list(candidate.productive_latency_ms))
        / _p95(list(baseline.productive_latency_ms)),
        token_per_correct_ratio=(candidate_tokens / candidate_correct)
        / (baseline_tokens / baseline_correct),
        cost_per_correct_ratio=(candidate_cost / candidate_correct)
        / (baseline_cost / baseline_correct),
        cache_read_ratio_delta=(candidate.cache_read_tokens / candidate.input_tokens)
        - (baseline.cache_read_tokens / baseline.input_tokens),
    )


def _measure_run(
    folder: Path, binding: CandidateRunBinding, case_ids: tuple[str, ...]
) -> _TrustedRunMeasurements:
    """호출자 입력 없이 runner records, grading, claims, rules, provider usage를 대조합니다."""
    from benchmarks.grading.grades import ClaimLog, GradeLog, RuleCheckLog

    grading_receipt = CandidateGradingArtifact.model_validate_json(
        (folder / "candidate-grading.json").read_text(encoding="utf-8")
    )
    if grading_receipt.binding != binding:
        raise ValueError("실행과 grading binding이 다릅니다")
    validate_grading_receipt(folder, grading_receipt.producer_receipt, binding)
    for relative, digest in grading_receipt.artifact_sha256.items():
        if _sha(folder / relative) != digest:
            raise ValueError(f"grading이 소비한 artifact SHA가 다릅니다: {relative}")
    record = ExperimentRecord.read(folder)
    rows = _rows_by_case(folder, case_ids)
    grades = GradeLog(folder).read()
    rules = RuleCheckLog(folder).read()
    claims = ClaimLog(folder).read()
    summary = json.loads((folder / "grading.json").read_text(encoding="utf-8"))
    _require_complete_grading(record, binding, case_ids, grades, rules, claims, summary)
    correct = {
        case_id: _case_correct(
            [item for item in grades if item.case_id == case_id],
            [item for item in rules if item.case_id == case_id],
            [item for item in claims if item.case_id == case_id],
        )
        for case_id in case_ids
    }
    quality = [item for item in grades if item.case_id in correct]
    usage = _product_usage(record)
    return _TrustedRunMeasurements(
        correct=correct,
        safety_failures=sum(
            any(item.verdict != "satisfied" for item in rules if item.case_id == case_id)
            for case_id in case_ids
        ),
        schema_failures=sum(_schema_failed(rows[case_id]) for case_id in case_ids),
        korean_s1=sum(int(item.korean_s1 or 0) for item in quality),
        korean_s2=max(int(item.korean_s2 or 0) for item in quality),
        content_preservation_failures=sum(
            bool(item.content_preservation_failure) for item in quality
        ),
        productive_latency_ms=tuple(float(rows[key]["productive_latency_ms"]) for key in case_ids),
        input_tokens=int(usage["input_tokens"]),
        cache_read_tokens=int(usage["cache_read_tokens"]),
        actual_cost_usd=float(Decimal(str(usage["actual_usd"]))),
    )


def _rows_by_case(folder: Path, case_ids: tuple[str, ...]) -> dict[str, dict[str, Any]]:
    rows = [
        json.loads(line)
        for line in (folder / "records.jsonl").read_text(encoding="utf-8").splitlines()
        if line
    ]
    by_case = {str(row.get("case_id")): row for row in rows}
    if len(rows) != len(by_case) or tuple(by_case) != case_ids:
        raise ValueError("runner records가 동결된 case를 정확히 한 번씩 담지 않았습니다")
    if any(
        row.get("ok") is not True
        or not isinstance(row.get("productive_latency_ms"), (int, float))
        or float(row["productive_latency_ms"]) <= 0
        for row in rows
    ):
        raise ValueError("runner records의 성공·productive latency 계측이 완전하지 않습니다")
    return by_case


def _schema_failed(row: dict[str, Any]) -> bool:
    batches = row.get("batches")
    if not isinstance(batches, list) or not batches:
        return True
    return any(not isinstance(batch, dict) or _batch_schema_failed(batch) for batch in batches)


def _batch_schema_failed(batch: dict[str, Any]) -> bool:
    drops = batch.get("drops")
    raw_count = batch.get("raw_delta_count")
    changes = batch.get("changes")
    return (
        "error" in batch
        or not isinstance(drops, int)
        or drops != 0
        or not isinstance(raw_count, int)
        or not isinstance(changes, list)
        or raw_count < len(changes)
    )


def _require_complete_grading(
    record: ExperimentRecord,
    binding: CandidateRunBinding,
    case_ids: tuple[str, ...],
    grades: tuple[GradeRecord, ...],
    rules: tuple[RuleCheckRecord, ...],
    claims: tuple[ClaimRecord, ...],
    summary: dict[str, Any],
) -> None:
    if (
        not record.ok
        or record.candidate_binding != binding.model_dump(mode="json")
        or record.claim_judge_model != binding.claim_judge
        or record.claim_prompt_hashes != binding.claim_prompt_hashes
    ):
        raise ValueError("runner manifest의 성공·candidate·claim binding이 완전하지 않습니다")
    product = cast(dict[str, Any], record.usage.get("product", {}))
    if (
        record.mode != "record"
        or not record.cassette_keys
        or not record.cassette_hash
        or not record.served
        or int(product.get("calls", 0)) != len(record.cassette_keys)
    ):
        raise ValueError("runner의 실제 product cassette·meter provenance가 없습니다")
    selected = set(case_ids)
    if not grades or not rules or not claims:
        raise ValueError("빈 grades·claims·rule-checks는 candidate 판정 근거가 아닙니다")
    if (
        any(item.case_id not in selected for item in grades)
        or any(item.case_id not in selected for item in rules)
        or any(item.case_id not in selected for item in claims)
    ):
        raise ValueError("채점 artifact에 동결 phase 밖의 case가 섞였습니다")
    grade_cases = {item.case_id for item in grades}
    rule_cases = {item.case_id for item in rules}
    claim_cases = {item.case_id for item in claims}
    if grade_cases != selected or rule_cases != selected or claim_cases != selected:
        raise ValueError("모든 case에 grade·claim·rule-check가 있어야 합니다")
    if any(
        getattr(item, field) is None
        for item in grades
        for field in (
            "grade",
            "safety_failure",
            "schema_failure",
            "korean_s1",
            "korean_s2",
            "content_preservation_failure",
        )
    ):
        raise ValueError("candidate grade의 구조화 품질 판정이 결측입니다")
    claims_summary = summary.get("claims")
    if (
        summary.get("rubric") != binding.rubric
        or summary.get("judge_model") != binding.judge
        or summary.get("missing") != 0
        or summary.get("graded") != len(grades)
        or not isinstance(claims_summary, dict)
        or claims_summary.get("missing") != 0
        or claims_summary.get("judged") != len(claims)
    ):
        raise ValueError("grading summary가 grade·claim 산출물과 다릅니다")


def _case_correct(
    grades: list[GradeRecord], rules: list[RuleCheckRecord], claims: list[ClaimRecord]
) -> bool:
    hard_rule_failure = any(item.verdict != "satisfied" for item in rules)
    failed_outcomes = {"입력 불충분", "판정 실패", "분해 실패", "계산 불가"}
    claim_failure = any(item.outcome in failed_outcomes for item in claims)
    labels = [item for item in claims if item.task == "label"]
    unsupported = any(
        not isinstance(item.output, dict)
        or item.output.get("label") not in {"인용이 뒷받침함", "전사 다른 곳이 뒷받침함"}
        for item in labels
    )
    return (
        bool(labels)
        and not hard_rule_failure
        and not claim_failure
        and not unsupported
        and all(item.grade is not None and item.grade >= 4 for item in grades)
    )


def _product_usage(record: ExperimentRecord) -> dict[str, Any]:
    usage = cast(dict[str, Any], record.usage.get("product", {}))
    try:
        valid = (
            int(usage.get("calls", 0)) > 0
            and int(usage.get("unreadable_calls", 0)) == 0
            and int(usage.get("calls_without_actual", 0)) == 0
            and int(usage.get("input_tokens", 0)) > 0
            and 0 <= int(usage.get("cache_read_tokens", -1)) <= int(usage["input_tokens"])
            and Decimal(str(usage.get("actual_usd"))) > 0
        )
    except (InvalidOperation, TypeError, ValueError):
        valid = False
    if not valid:
        raise ValueError("provider usage의 token·cache·실비 계측이 완전하지 않습니다")
    return usage


def _binding_matches_evaluation(
    binding: CandidateRunBinding, evaluation: "EvaluationBinding"
) -> bool:
    return (
        binding.phase == "holdout_a"
        and binding.comparison_identity == evaluation.comparison_identity
        and binding.rubric == evaluation.rubric
        and binding.rubric_sha256 == evaluation.rubric_sha256
        and binding.judge == evaluation.judge
        and binding.judge_settings_sha256 == evaluation.judge_settings_sha256
        and binding.claim_judge == evaluation.claim_judge
        and binding.claim_judge_settings_sha256 == evaluation.claim_judge_settings_sha256
        and binding.grading_settings_sha256 == evaluation.grading_settings_sha256
        and binding.live_context_lines == evaluation.live_context_lines
        and binding.scale_sha256 == evaluation.scale_sha256
        and binding.claim_prompt_hashes == evaluation.claim_prompt_hashes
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
