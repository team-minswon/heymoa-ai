"""후보 실행 전에 잠그는 설계·평가 묶음입니다."""

import hashlib
import json
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from benchmarks.experiment.candidate_bundle_phase import ExperimentPhase, HoldoutPart
from benchmarks.experiment.candidate_evaluation import EvaluationBinding
from benchmarks.experiment.candidate_lanes import LaneIdentity
from benchmarks.experiment.candidate_partition import DatasetBinding
from benchmarks.experiment.candidate_power import PowerBinding
from benchmarks.experiment.definition import Workflow

__all__ = [
    "CandidateBundle",
    "ExperimentPhase",
    "HoldoutPart",
    "runtime_binding_hash",
    "bundle_hash",
    "bundle_problems",
    "load_bundle",
]


class FrozenArtifact(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    path: str = Field(min_length=1)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class HoldoutPolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    a: str = Field(min_length=1)
    b: str = Field(min_length=1)
    a_uses: int = Field(ge=1, le=1)
    b_uses: int = Field(ge=1, le=1)


class ConditionBinding(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1)
    declaration_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    policy_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    model_spec_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    prompt_hashes: dict[str, str]


class RuntimeBinding(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    workflow: Workflow
    experimental_lane: str = Field(min_length=1)
    lane_implementation: LaneIdentity
    benchmark_settings: dict[str, Any]
    conditions: tuple[ConditionBinding, ...] = Field(min_length=1)
    output_schema_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_manifest: str = Field(min_length=1)
    source_manifest_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def require_hash(self) -> "RuntimeBinding":
        if self.sha256 != runtime_binding_hash(self):
            raise ValueError("runtime binding hash가 내용과 다릅니다")
        return self


class Rubric(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    metric: str = Field(min_length=1)
    decision: str = Field(min_length=1)
    hypothesis: bool


class RetrievalPlan(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    required_lanes: tuple[str, ...] = Field(min_length=1)
    execution: str = Field(min_length=1)
    undeclared_lane: str = Field(min_length=1)


class CandidateBundle(BaseModel):
    """실행 결과를 보기 전에 고정하는 후보 전체입니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: int = Field(ge=1)
    candidate_bundle: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    phase: ExperimentPhase
    experimental_lanes: tuple[str, ...] = Field(min_length=1)
    frozen_artifacts: tuple[FrozenArtifact, ...] = Field(min_length=1)
    smoke_sequence: tuple[int, ...]
    holdout: HoldoutPolicy
    dataset: DatasetBinding
    power: PowerBinding
    runtime_binding: RuntimeBinding
    evaluation: EvaluationBinding
    rubrics: dict[str, Rubric]
    decision: str = Field(min_length=1)
    retrieval: RetrievalPlan | None = None
    hypotheses: tuple[str, ...] = Field(min_length=1)
    review_questions: tuple[str, ...] = Field(min_length=1)
    external_meeting_body: str = Field(pattern="^forbidden$")

    @model_validator(mode="after")
    def require_preregistered_shape(self) -> "CandidateBundle":
        if self.phase is not ExperimentPhase.DESIGN_REVIEW:
            raise ValueError("candidate bundle은 design_review 단계에서 고정해야 합니다")
        if self.smoke_sequence != (1, 2, 4):
            raise ValueError("smoke 순서는 1, 2, 4로 고정해야 합니다")
        required = {
            "accuracy",
            "safety",
            "schema",
            "korean",
            "latency",
            "cache",
            "token",
            "cost",
        }
        if missing := sorted(required - self.rubrics.keys()):
            raise ValueError(f"필수 rubric이 없습니다: {', '.join(missing)}")
        if len(set(self.experimental_lanes)) != len(self.experimental_lanes):
            raise ValueError("experimental_lanes가 겹칩니다")
        frozen = {artifact.path for artifact in self.frozen_artifacts}
        required_artifacts = {
            self.dataset.partition_artifact,
            self.dataset.structure_artifact,
            self.power.artifact,
            self.runtime_binding.source_manifest,
            self.evaluation.baseline.definition_artifact,
        }
        if missing := sorted(required_artifacts - frozen):
            raise ValueError(f"동결 목록에 dataset/power artifact가 없습니다: {', '.join(missing)}")
        return self


def load_bundle(path: Path) -> CandidateBundle:
    """후보 YAML을 읽습니다."""
    return CandidateBundle.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def bundle_hash(bundle: CandidateBundle) -> str:
    """검토가 가리킬 canonical SHA-256을 계산합니다."""
    canonical = json.dumps(
        bundle.model_dump(mode="json"), ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def runtime_binding_hash(binding: RuntimeBinding) -> str:
    """자기 hash를 제외한 실제 runner binding의 SHA-256입니다."""
    value = binding.model_dump(mode="json", exclude={"sha256"})
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def bundle_problems(bundle: CandidateBundle, root: Path) -> tuple[str, ...]:
    """고정 artifact가 선언한 바이트와 같은지 확인합니다."""
    problems: list[str] = []
    base = root.resolve()
    for artifact in bundle.frozen_artifacts:
        path = (root / artifact.path).resolve()
        if not path.is_relative_to(base):
            problems.append(f"frozen artifact가 bundle 폴더 밖입니다: {artifact.path}")
        elif not path.is_file():
            problems.append(f"frozen artifact가 없습니다: {artifact.path}")
        elif hashlib.sha256(path.read_bytes()).hexdigest() != artifact.sha256:
            problems.append(f"frozen artifact hash가 다릅니다: {artifact.path}")
    problems.extend(_phase_plan_problems(bundle, root))
    return tuple(problems)


def _phase_plan_problems(bundle: CandidateBundle, root: Path) -> tuple[str, ...]:
    """실행 순서 문서가 현재 comparison identity를 가리키는지 확인합니다."""
    artifact = next(
        (item for item in bundle.frozen_artifacts if item.path == "phase-plan.yaml"), None
    )
    if artifact is None:
        return ("frozen phase-plan.yaml이 없습니다",)
    try:
        plan = yaml.safe_load((root / artifact.path).read_text(encoding="utf-8"))
        identity = plan["holdout_evaluation"]["comparison_identity"]
    except (OSError, KeyError, TypeError, yaml.YAMLError) as error:
        return (f"phase plan의 comparison identity를 읽지 못했습니다: {error}",)
    if identity != bundle.evaluation.comparison_identity:
        return ("phase plan의 comparison identity가 candidate bundle과 다릅니다",)
    return ()
