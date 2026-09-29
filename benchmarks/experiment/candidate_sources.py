"""후보 실행이 실제로 거치는 source dependency closure입니다."""

import ast
import hashlib
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

__all__ = [
    "SourceManifest",
    "discover_source_closure",
    "load_source_manifest",
    "source_problems",
    "runtime_source_dependencies",
]

_REQUIRED_ROLES = {
    "assembly",
    "classifier_graph_resolver",
    "validator_output_compiler",
    "policy_config",
    "grading",
    "candidate_execution",
    "dataset_generator",
    "lockfile",
    "import_closure",
}

_ENTRYPOINTS = (
    "benchmarks/index.py",
    "benchmarks/experiment/runner.py",
    "benchmarks/grading/run.py",
    "benchmarks/grading/execution/context.py",
    "benchmarks/grading/seats.py",
    "src/heymoa/infrastructure/agent/live/classifier.py",
    "src/heymoa/infrastructure/persistence/search/proposal_index.py",
    "src/heymoa/infrastructure/server/live_client.py",
    "src/heymoa/infrastructure/server/schemas/live.py",
)

_RUNTIME_GLOBS = (
    "benchmarks/grading/claims/prompts/*.md",
    "benchmarks/grading/claims/prompts/*.yaml",
    "benchmarks/grading/rubrics/*.yaml",
)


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
    declared = {item.path for item in manifest.files}
    if missing := sorted(set(discover_source_closure(repo)) - declared):
        problems.append(f"source manifest import closure가 빠졌습니다: {', '.join(missing)}")
    if missing := sorted(set(runtime_source_dependencies(repo)) - declared):
        problems.append(f"source manifest runtime dependency가 빠졌습니다: {', '.join(missing)}")
    return tuple(problems)


def runtime_source_dependencies(repo: Path) -> tuple[str, ...]:
    """코드 import가 아닌 파일 로딩으로 소비하는 채점 prompt·설정을 열거합니다."""
    return tuple(
        sorted(
            path.relative_to(repo).as_posix()
            for pattern in _RUNTIME_GLOBS
            for path in repo.glob(pattern)
            if path.is_file()
        )
    )


def discover_source_closure(repo: Path) -> tuple[str, ...]:
    """실행·채점 entrypoint의 레포 내부 AST import closure를 결정론적으로 찾습니다."""
    modules = _module_paths(repo)
    pending = list(_ENTRYPOINTS)
    found: set[str] = set()
    while pending:
        relative = pending.pop()
        if relative in found:
            continue
        found.add(relative)
        path = repo / relative
        if not path.is_file() or path.suffix != ".py":
            continue
        for module in _imports(path, relative):
            for candidate in (module, module.rsplit(".", 1)[0] if "." in module else module):
                dependency = modules.get(candidate)
                if dependency is not None and dependency not in found:
                    pending.append(dependency)
    return tuple(sorted(found))


def _module_paths(repo: Path) -> dict[str, str]:
    paths: dict[str, str] = {}
    for root, prefix in ((repo / "benchmarks", "benchmarks"), (repo / "src/heymoa", "heymoa")):
        if not root.is_dir():
            continue
        for path in root.rglob("*.py"):
            relative = path.relative_to(root)
            parts = relative.with_suffix("").parts
            module = (
                ".".join((prefix, *parts[:-1]))
                if parts[-1] == "__init__"
                else ".".join((prefix, *parts))
            )
            paths[module] = path.relative_to(repo).as_posix()
    return paths


def _imports(path: Path, relative: str) -> tuple[str, ...]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=relative)
    current = _module_name(relative)
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = _absolute_import(current, node.module or "", node.level)
            found.add(base)
            found.update(f"{base}.{alias.name}" for alias in node.names if alias.name != "*")
    return tuple(sorted(found))


def _module_name(relative: str) -> str:
    path = Path(relative)
    parts = path.with_suffix("").parts
    if parts[0] == "src":
        parts = parts[1:]
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _absolute_import(current: str, module: str, level: int) -> str:
    if level == 0:
        return module
    package = current.split(".")[:-1]
    prefix = package[: len(package) - level + 1]
    return ".".join((*prefix, module)) if module else ".".join(prefix)
