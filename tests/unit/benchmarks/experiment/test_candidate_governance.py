"""APP-600 후보가 승인·순서·노출 규칙을 건너뛰지 못하는지 검증합니다."""

import hashlib
import json
import shutil
import subprocess
from datetime import date
from pathlib import Path

import pytest
import yaml

from benchmarks.cassette.store import Mode
from benchmarks.experiment.candidate_bundle import bundle_hash, bundle_problems, load_bundle
from benchmarks.experiment.definition import Experiment
from benchmarks.experiment.execution_ledger import ExecutionEntry, ExecutionLedger, ExecutionStatus
from benchmarks.experiment.preflight import (
    NotReadyError,
    Workspace,
    problems_of,
    record_candidate_execution,
)
from benchmarks.experiment.runner import run_experiment
from benchmarks.settings import DEFAULT_SETTINGS, load_settings
from tests.paths import DATASETS, ROOT

_CANDIDATE = ROOT / "benchmarks" / "experiment" / "candidates" / "app-600"
_EXAMPLE = ROOT / "benchmarks" / "experiment" / "examples" / "live-prompt.yaml"


def _git(*args: str, cwd: Path | None = None) -> None:
    subprocess.run(  # noqa: S603, S607
        ["git", *args],
        check=True,
        cwd=cwd,
        env={
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@t",
            "PATH": "/usr/bin:/bin",
        },
    )


def _workspace(tmp_path: Path) -> Workspace:
    repo = tmp_path / "repo"
    _git("init", "-q", str(repo))
    _git("commit", "-q", "--allow-empty", "-m", "x", cwd=repo)
    definitions = tmp_path / "definitions"
    shutil.copytree(_CANDIDATE, definitions / "app-600")
    cassettes = tmp_path / "cassettes"
    cassettes.mkdir()
    (cassettes / "recording.json").write_text("{}", encoding="utf-8")
    return Workspace(
        repo=repo,
        datasets=DATASETS,
        cassettes=cassettes,
        results=tmp_path / "results",
        definitions=definitions,
        execution_ledger=tmp_path / "execution-ledger.jsonl",
    )


def _approve(workspace: Workspace, exposure: str = "ENFORCE_SINGLE") -> None:
    path = workspace.definitions / "app-600" / "design-review.yaml"
    review = yaml.safe_load(path.read_text(encoding="utf-8"))
    review.update(status="APPROVE", holdout_a_exposure=exposure)
    path.write_text(yaml.safe_dump(review, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _experiment(**overrides: object) -> Experiment:
    values = dict(yaml.safe_load(_EXAMPLE.read_text(encoding="utf-8")))
    values.update(
        candidate_bundle="app-600/candidate-bundle.yaml",
        design_review="app-600/design-review.yaml",
        experimental_lane="live.s1",
        phase="smoke_1",
        max_cases=1,
    )
    values.update(overrides)
    return Experiment.model_validate(values)


def _candidate_problems(experiment: Experiment, workspace: Workspace) -> tuple[str, ...]:
    markers = (
        "candidate",
        "design review",
        "lane",
        "smoke_",
        "holdout",
        "회의 본문",
        "retrieval",
        "artifact",
    )
    return tuple(
        problem
        for problem in problems_of(experiment, workspace, minimum_samples=1)
        if any(marker in problem for marker in markers)
    )


def test_레포의_candidate_bundle_hash와_frozen_artifact가_일치한다() -> None:
    path = _CANDIDATE / "candidate-bundle.yaml"
    bundle = load_bundle(path)
    review = yaml.safe_load((_CANDIDATE / "design-review.yaml").read_text(encoding="utf-8"))
    assert bundle_problems(bundle, path.parent) == ()
    assert bundle_hash(bundle) == review["bundle_hash"]


def test_pending_review는_smoke를_막는다(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    assert any("PENDING" in problem for problem in _candidate_problems(_experiment(), workspace))


def test_승인한_smoke_1만_첫_실행을_연다(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _approve(workspace)
    assert _candidate_problems(_experiment(), workspace) == ()


def test_미선언_lane과_retrieval_실행_누락을_막는다(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _approve(workspace)
    undeclared = _candidate_problems(_experiment(experimental_lane="live.unknown"), workspace)
    retrieval = _candidate_problems(
        _experiment(experimental_lane="live.retrieval.surface"), workspace
    )
    assert any("선언하지 않은 lane" in problem for problem in undeclared)
    assert any("실제 검색 실행" in problem for problem in retrieval)


def test_smoke_1_완료_전_smoke_2를_막는다(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _approve(workspace)
    problems = _candidate_problems(_experiment(phase="smoke_2", max_cases=2), workspace)
    assert any("smoke_1 완료 전" in problem for problem in problems)


def test_reviewer가_고르면_holdout_a도_한번만_연다(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _approve(workspace)
    bundle = load_bundle(workspace.definitions / "app-600" / "candidate-bundle.yaml")
    ledger = ExecutionLedger(workspace.execution_ledger)  # type: ignore[arg-type]
    for phase in ("smoke_4", "holdout_a"):
        ledger.append(
            ExecutionEntry(
                candidate_bundle=bundle.candidate_bundle,
                bundle_hash=bundle_hash(bundle),
                experiment="app-600",
                lane="live.s1",
                phase=phase,
                holdout="a" if phase == "holdout_a" else "none",
                status="finished",
            )
        )
    problems = _candidate_problems(
        _experiment(phase="holdout_a", max_cases=None, holdout="a"), workspace
    )
    assert any("holdout A도" in problem for problem in problems)


def test_실제_회의_본문은_외부모드만_막는다(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _approve(workspace)
    replay = _candidate_problems(_experiment(data_class="meeting_body"), workspace)
    record = _candidate_problems(
        _experiment(data_class="meeting_body", mode=Mode.RECORD, max_usd="1"), workspace
    )
    assert not any("회의 본문" in problem for problem in replay)
    assert any("회의 본문" in problem for problem in record)


def test_frozen_artifact_변경은_review_hash와_무관하게_막는다(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _approve(workspace)
    artifact = workspace.definitions / "app-600" / "compiled-prompt.md"
    artifact.write_text(artifact.read_text(encoding="utf-8") + "\n변경", encoding="utf-8")
    assert any(
        "artifact hash" in problem for problem in _candidate_problems(_experiment(), workspace)
    )


def test_차단도_같은_execution_ledger에_남긴다(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    experiment = _experiment()
    record_candidate_execution(
        experiment, workspace, ExecutionStatus.BLOCKED, reason="design review PENDING"
    )
    bundle = load_bundle(workspace.definitions / "app-600" / "candidate-bundle.yaml")
    entries = ExecutionLedger(workspace.execution_ledger).entries(  # type: ignore[arg-type]
        bundle.candidate_bundle, bundle_hash(bundle)
    )
    assert [(entry.status, entry.reason) for entry in entries] == [
        ("blocked", "design review PENDING")
    ]


async def test_runner는_pending_review를_실행전에_원장에_남긴다(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    experiment = _experiment()
    with pytest.raises(NotReadyError, match="PENDING"):
        await run_experiment(
            experiment,
            workspace,
            on=date(2026, 9, 15),
            settings=load_settings(DEFAULT_SETTINGS),
        )
    bundle = load_bundle(workspace.definitions / "app-600" / "candidate-bundle.yaml")
    entries = ExecutionLedger(workspace.execution_ledger).entries(  # type: ignore[arg-type]
        bundle.candidate_bundle, bundle_hash(bundle)
    )
    assert len(entries) == 1
    assert entries[0].status == "blocked"
    assert "PENDING" in entries[0].reason


def test_declared_artifact_hash_is_sha256() -> None:
    bundle = load_bundle(_CANDIDATE / "candidate-bundle.yaml")
    for artifact in bundle.frozen_artifacts:
        content = (_CANDIDATE / artifact.path).read_bytes()
        assert hashlib.sha256(content).hexdigest() == artifact.sha256


def test_한국어_rubric은_taxonomy의_s1_s2를_축약하지_않는다() -> None:
    rubric = yaml.safe_load((_CANDIDATE / "korean-rubric.yaml").read_text(encoding="utf-8"))
    assert set(rubric["taxonomy_s1"]) == {
        "A-1",
        "A-3",
        "A-7",
        "A-8",
        "A-16",
        "C-5",
        "C-8",
        "C-11",
        "D-1",
        "D-2",
        "D-3",
        "D-4",
    }
    assert len(rubric["taxonomy_s2"]) == 55
    assert rubric["measurement"]["subject"] == "user_visible_raw_generation"
    assert rubric["measurement"]["postprocessed_output_is_ineligible"] is True
    assert set(rubric["hard_failures"]) >= {
        "meaning_changed",
        "number_changed",
        "proper_noun_changed",
    }


def test_output_schema는_strict하고_새_생성_kind만_허용한다() -> None:
    schema = json.loads((_CANDIDATE / "output-schema.json").read_text(encoding="utf-8"))
    assert schema["additionalProperties"] is False
    kinds = schema["$defs"]["DraftUnit"]["properties"]["kind"]["enum"]
    assert kinds == ["DECISION", "ACTION_ITEM", "ISSUE", "STATUS_REPORT", "INSIGHT", None]
