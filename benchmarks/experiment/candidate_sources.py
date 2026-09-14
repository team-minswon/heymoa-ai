"""후보 실행이 실제로 거치는 source dependency closure입니다."""

import hashlib
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

__all__ = ["SourceManifest", "load_source_manifest", "source_problems"]

_REQUIRED_ROLES = {
    "assembly",
    "classifier_graph_resolver",
    "validator_output_compiler",
    "policy_config",
    "grading",
    "candidate_execution",
    "dataset_generator",
    "lockfile",
}


class SourceFile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    path: str = Field(min_length=1)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class SourceManifest(BaseModel):
    """검토자가 파일별로 재현할 수 있는 실행 source 목록입니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: int = Field(ge=1)
    root: str = Field(pattern="^repository$")
    roles: dict[str, tuple[str, ...]]
    files: tuple[SourceFile, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def require_complete_roles(self) -> "SourceManifest":
        if set(self.roles) != _REQUIRED_ROLES:
            raise ValueError("source manifest의 실행 역할 목록이 완전하지 않습니다")
        paths = [item.path for item in self.files]
        if len(paths) != len(set(paths)):
            raise ValueError("source manifest 파일 경로가 겹칩니다")
        declared = set(paths)
        referenced = {path for role in self.roles.values() for path in role}
        if declared != referenced:
            raise ValueError("source manifest 역할과 파일 목록이 다릅니다")
        if self.roles["lockfile"] != ("uv.lock",):
            raise ValueError("source manifest는 uv.lock을 실행 dependency로 고정해야 합니다")
        return self


def load_source_manifest(path: Path) -> SourceManifest:
    """동결된 source manifest를 읽습니다."""
    return SourceManifest.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def source_problems(manifest: SourceManifest, repo: Path) -> tuple[str, ...]:
    """현재 source closure를 파일별 hash와 대조합니다."""
    root = repo.resolve()
    problems = []
    for item in manifest.files:
        path = (repo / item.path).resolve()
        if not path.is_relative_to(root):
            problems.append(f"source manifest 경로가 repository 밖입니다: {item.path}")
        elif not path.is_file():
            problems.append(f"source manifest 파일이 없습니다: {item.path}")
        elif hashlib.sha256(path.read_bytes()).hexdigest() != item.sha256:
            problems.append(f"source manifest hash가 다릅니다: {item.path}")
    return tuple(problems)
