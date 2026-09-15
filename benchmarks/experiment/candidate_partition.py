"""Candidate dataset의 case와 원천 group partition 계약입니다."""

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from benchmarks.datasets.card import DataClass
from benchmarks.experiment.candidate_bundle_phase import ExperimentPhase

__all__ = [
    "DatasetBinding",
    "DatasetPartition",
    "PartitionCase",
    "load_partition",
    "phase_cases",
]

_GROUPS = {"smoke", "holdout_a", "holdout_b"}


class PartitionCase(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    case_id: str = Field(min_length=1)
    source_project_id: str = Field(min_length=1)
    source_meeting_id: str = Field(min_length=1)
    scenario_family: str = Field(min_length=1)
    normalized_template_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    semantic_structure_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    expectation_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    primary_kind: str = Field(min_length=1)
    primary_operation: str = Field(min_length=1)
    semantic_operation: str = Field(min_length=1)


class DatasetPartition(BaseModel):
    """Case ID뿐 아니라 독립성 판단에 쓰는 원천 group을 동결합니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: int = Field(ge=1)
    group_keys: tuple[str, ...]
    template_key: str = Field(pattern="^normalized_template_sha256$")
    groups: dict[str, tuple[PartitionCase, ...]]

    @model_validator(mode="after")
    def require_disjoint_groups(self) -> "DatasetPartition":
        if self.group_keys != (
            "source_project_id",
            "source_meeting_id",
            "scenario_family",
        ):
            raise ValueError(
                "source project/meeting/scenario family group key를 모두 고정해야 합니다"
            )
        if set(self.groups) != _GROUPS:
            raise ValueError("partition group은 smoke, holdout_a, holdout_b여야 합니다")
        all_cases = [case for name in sorted(self.groups) for case in self.groups[name]]
        _require_unique(all_cases, "case_id")
        _require_unique(all_cases, "source_project_id")
        _require_unique(all_cases, "source_meeting_id")
        _require_unique(all_cases, "scenario_family")
        _require_unique(all_cases, "normalized_template_sha256")
        _require_unique(all_cases, "semantic_structure_sha256")
        if len(self.groups["smoke"]) != 4:
            raise ValueError("smoke group은 정확히 4건이어야 합니다")
        return self


class DatasetBinding(BaseModel):
    """결과를 보기 전에 잠근 데이터와 partition artifact입니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1)
    data_class: DataClass
    fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    group_keys: tuple[str, ...]
    partition_artifact: str = Field(min_length=1)
    structure_artifact: str = Field(min_length=1)


def _require_unique(cases: list[PartitionCase], field: str) -> None:
    values = [str(getattr(case, field)) for case in cases]
    if len(values) != len(set(values)):
        raise ValueError(f"partition 사이에 {field}가 겹칩니다")


def load_partition(path: Path) -> DatasetPartition:
    """동결 partition YAML을 읽습니다."""
    return DatasetPartition.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def phase_cases(
    partition: DatasetPartition, phase: ExperimentPhase | None
) -> tuple[PartitionCase, ...]:
    """1→2→4 smoke와 holdout group을 phase에 맞춰 고릅니다."""
    if phase is ExperimentPhase.SMOKE_1:
        return partition.groups["smoke"][:1]
    if phase is ExperimentPhase.SMOKE_2:
        return partition.groups["smoke"][:2]
    if phase is ExperimentPhase.SMOKE_4:
        return partition.groups["smoke"]
    if phase is ExperimentPhase.HOLDOUT_A:
        return partition.groups["holdout_a"]
    if phase is ExperimentPhase.HOLDOUT_B:
        return partition.groups["holdout_b"]
    return ()
