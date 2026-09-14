"""APP-600 후보가 승인·순서·노출 규칙을 건너뛰지 못하는지 검증합니다."""

import hashlib
import json
import shutil
import subprocess
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

import benchmarks.experiment.runner as runner_module
from benchmarks.datasets.card import load_card
from benchmarks.datasets.loading import load_sessions
from benchmarks.experiment.candidate_binding import output_schema_of
from benchmarks.experiment.candidate_bundle import bundle_hash, bundle_problems, load_bundle
from benchmarks.experiment.candidate_partition import load_partition
from benchmarks.experiment.candidate_power import load_power_plan, power_at, power_problems
from benchmarks.experiment.definition import Experiment
from benchmarks.experiment.design_review import load_review
from benchmarks.experiment.execution_ledger import (
    AlreadyConsumedError,
    ExecutionEntry,
    ExecutionLedger,
    ExecutionStatus,
)
from benchmarks.experiment.preflight import (
    NotReadyError,
    PaidRun,
    Workspace,
    problems_of,
    record_candidate_execution,
)
from benchmarks.experiment.runner import run_experiment
from benchmarks.live.expectations import load_expectations
from benchmarks.settings import DEFAULT_SETTINGS, load_settings
from heymoa.infrastructure.policies.loading import load_policies
from tests.paths import DATASETS, ROOT

_CANDIDATE = ROOT / "benchmarks" / "experiment" / "candidates" / "app-600"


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
    values: dict[str, object] = {
        "name": "app-600-live-s1",
        "kind": "probe",
        "workflow": "live",
        "variable": "prompt",
        "dataset": "synthetic-live-power-226",
        "mode": "replay",
        "conditions": [
            {"name": "candidate", "prompts": {"live/context": "app-600/compiled-prompt.md"}}
        ],
        "candidate_bundle": "app-600/candidate-bundle.yaml",
        "design_review": "app-600/design-review.yaml",
        "experimental_lane": "live.s1",
        "phase": "smoke_1",
        "max_cases": 1,
    }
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
        "schema",
        "index-backed",
        "dataset",
        "분류",
        "source",
    )
    return tuple(
        problem
        for problem in problems_of(experiment, workspace, minimum_samples=1)
        if any(marker in problem for marker in markers)
    )


def _reservation(path: str, bundle_name: str, digest: str, phase: str, holdout: str) -> bool:
    ledger = ExecutionLedger(Path(path))
    entry = ExecutionEntry(
        candidate_bundle=bundle_name,
        bundle_hash=digest,
        experiment="app-600",
        lane="live.s1",
        phase=phase,
        holdout=holdout,
        status=ExecutionStatus.RESERVED.value,
    )
    try:
        ledger.reserve(entry)
    except AlreadyConsumedError:
        return False
    return True


def test_레포의_candidate_bundle_hash와_frozen_artifact가_일치한다() -> None:
    path = _CANDIDATE / "candidate-bundle.yaml"
    bundle = load_bundle(path)
    review = yaml.safe_load((_CANDIDATE / "design-review.yaml").read_text(encoding="utf-8"))
    assert bundle_problems(bundle, path.parent) == ()
    assert bundle_hash(bundle) == review["bundle_hash"]


def test_request_changes_review는_smoke를_막는다(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    assert any(
        "REQUEST_CHANGES" in problem for problem in _candidate_problems(_experiment(), workspace)
    )


def test_approve로만_바꾸면_smoke_1_preflight가_통과한다(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _approve(workspace)
    assert problems_of(_experiment(), workspace, minimum_samples=1) == ()


def test_prompt나_policy_override가_승인_binding과_다르면_막는다(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _approve(workspace)
    changed = _experiment(
        conditions=[
            {
                "name": "candidate",
                "prompts": {"live/context": "app-600/compiled-prompt.md"},
                "overrides": {"live.context.effort": "low"},
            }
        ]
    )
    assert any(
        "prompt·model·policy override binding" in problem
        for problem in _candidate_problems(changed, workspace)
    )


def test_chat_workflow에_live_lane을_붙여도_막는다(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _approve(workspace)
    assert any(
        "runtime binding" in problem
        for problem in _candidate_problems(_experiment(workflow="chat"), workspace)
    )


def test_구현에_연결되지_않은_선언_lane을_막는다(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _approve(workspace)
    assert any(
        "runtime binding" in problem
        for problem in _candidate_problems(_experiment(experimental_lane="live.s2"), workspace)
    )


def test_benchmark_live값이_달라지면_runtime_hash가_막는다(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _approve(workspace)
    settings = load_settings(DEFAULT_SETTINGS)
    changed = settings.model_copy(
        update={"live": settings.live.model_copy(update={"batch_lines": 7})}
    )
    failures = problems_of(_experiment(), workspace, settings=changed, minimum_samples=1)
    assert any("BenchmarkSettings.live" in problem for problem in failures)


def test_미선언_lane과_index_adapter없는_retrieval을_막는다(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _approve(workspace)
    undeclared = _candidate_problems(_experiment(experimental_lane="live.unknown"), workspace)
    retrieval = _candidate_problems(
        _experiment(experimental_lane="live.retrieval.surface"), workspace
    )
    assert any("선언하지 않은 lane" in problem for problem in undeclared)
    assert any("index-backed adapter" in problem for problem in retrieval)


def test_smoke_1_완료_전_smoke_2를_막는다(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _approve(workspace)
    problems = _candidate_problems(_experiment(phase="smoke_2", max_cases=2), workspace)
    assert any("smoke_1 완료 전" in problem for problem in problems)


def test_holdout_a도_실패여부와_무관하게_한번만_연다(tmp_path: Path) -> None:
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
    assert any("이미 소진" in problem for problem in problems)


def test_data_class_자기신고는_정의_schema가_거절한다() -> None:
    with pytest.raises(ValueError, match="data_class"):
        _experiment(data_class="synthetic")


def test_retrieval_실행증거_자기신고도_정의_schema가_거절한다() -> None:
    with pytest.raises(ValueError, match="retrieval_execution"):
        _experiment(retrieval_execution=True)


def test_미분류_dataset은_외부전송을_막는다(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    datasets = tmp_path / "datasets"
    shutil.copytree(DATASETS / "cards", datasets / "cards")
    shutil.copytree(DATASETS / "index", datasets / "index")
    card_path = datasets / "cards" / "synthetic-live-power-226.yaml"
    card = yaml.safe_load(card_path.read_text(encoding="utf-8"))
    card.pop("data_class")
    card_path.write_text(
        yaml.safe_dump(card, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    workspace = replace(workspace, datasets=datasets)
    problems = _candidate_problems(_experiment(mode="record", max_usd="1"), workspace)
    assert any("분류되지 않은 dataset" in problem for problem in problems)


def test_실제회의_card는_synthetic으로_기본처리하지_않는다() -> None:
    card = load_card("meetings-sessions-161", root=DATASETS)
    assert card.data_class is not None
    assert card.data_class.value == "meeting_body"


def test_실제회의_dataset의_외부전송을_card_분류로_막는다(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _approve(workspace)
    problems = _candidate_problems(
        _experiment(dataset="meetings-sessions-161", mode="record", max_usd="1"), workspace
    )
    assert any("실제 회의 본문" in problem for problem in problems)


def test_holdout_a_allow_reuse는_review_schema가_거절한다(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _approve(workspace, exposure="ALLOW_REUSE")
    with pytest.raises(ValueError, match="holdout_a_exposure"):
        load_review(workspace.definitions / "app-600" / "design-review.yaml")


def test_frozen_artifact_변경은_review_hash와_무관하게_막는다(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _approve(workspace)
    artifact = workspace.definitions / "app-600" / "compiled-prompt.md"
    artifact.write_text(artifact.read_text(encoding="utf-8") + "\n변경", encoding="utf-8")
    assert any(
        "artifact hash" in problem for problem in _candidate_problems(_experiment(), workspace)
    )


def test_bundle_변경은_기존_승인을_무효화한다(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _approve(workspace)
    path = workspace.definitions / "app-600" / "candidate-bundle.yaml"
    bundle = yaml.safe_load(path.read_text(encoding="utf-8"))
    bundle["decision"] += " 변경"
    path.write_text(yaml.safe_dump(bundle, allow_unicode=True, sort_keys=False), encoding="utf-8")
    assert any(
        "review 뒤 candidate bundle hash" in problem
        for problem in _candidate_problems(_experiment(), workspace)
    )


def test_power_plan은_최소_111건과_a_b_독립표본을_강제한다() -> None:
    bundle = load_bundle(_CANDIDATE / "candidate-bundle.yaml")
    plan = load_power_plan(_CANDIDATE / bundle.power.artifact)
    partition = load_partition(_CANDIDATE / bundle.dataset.partition_artifact)
    assert power_problems(plan, bundle.power) == ()
    assert plan.assumptions_are_hypotheses is True
    assert (plan.alpha, plan.target_power, plan.effect_difference) == (0.05, 0.8, 0.12)
    assert len(plan.sources) == 3
    assert plan.computed_minimum_cases == 111
    assert power_at(plan, 110) < plan.target_power <= power_at(plan, 111)
    assert len(partition.groups["holdout_a"]) == 111
    assert len(partition.groups["holdout_b"]) == 111


def test_holdout_code_gate는_100미만_사전등록을_거절한다(tmp_path: Path) -> None:
    path = tmp_path / "candidate-bundle.yaml"
    raw = yaml.safe_load((_CANDIDATE / "candidate-bundle.yaml").read_text(encoding="utf-8"))
    raw["power"]["minimum_holdout_cases"] = 99
    path.write_text(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8")
    with pytest.raises(ValueError, match="greater than or equal to 100"):
        load_bundle(path)


def test_partition은_case_project_meeting_group이_모두_disjoint다() -> None:
    bundle = load_bundle(_CANDIDATE / "candidate-bundle.yaml")
    partition = load_partition(_CANDIDATE / bundle.dataset.partition_artifact)
    cases = [case for group in partition.groups.values() for case in group]
    assert len(cases) == 226
    assert len({case.case_id for case in cases}) == 226
    assert len({case.source_project_id for case in cases}) == 226
    assert len({case.source_meeting_id for case in cases}) == 226


def test_source_group_index_변경은_fingerprint와_partition_gate가_막는다(
    tmp_path: Path,
) -> None:
    workspace = _workspace(tmp_path)
    _approve(workspace)
    datasets = tmp_path / "datasets"
    shutil.copytree(DATASETS / "cards", datasets / "cards")
    shutil.copytree(DATASETS / "index", datasets / "index")
    index = datasets / "index" / "synthetic-live-power-226" / "session.jsonl"
    rows = [json.loads(line) for line in index.read_text(encoding="utf-8").splitlines()]
    rows[0]["source_project_id"] = rows[4]["source_project_id"]
    index.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )
    failures = _candidate_problems(_experiment(), replace(workspace, datasets=datasets))
    assert any("fingerprint" in problem for problem in failures)
    assert any("source meeting/project group" in problem for problem in failures)


def test_생성_dataset은_226개_본문과_기대값을_가진다() -> None:
    folder = DATASETS / "samples" / "synthetic-live-power-226"
    sessions = load_sessions(load_card("synthetic-live-power-226", root=DATASETS), root=DATASETS)
    expectations = load_expectations(folder / "expect")
    assert len(sessions.sessions) == 226
    assert set(expectations) == {session.session_id for session in sessions.sessions}


def test_smoke_선택로딩은_holdout_본문을_읽지_않는다(tmp_path: Path) -> None:
    root = tmp_path / "datasets"
    shutil.copytree(DATASETS / "cards", root / "cards")
    shutil.copytree(
        DATASETS / "samples" / "synthetic-live-power-226",
        root / "samples" / "synthetic-live-power-226",
    )
    holdout = root / "samples" / "synthetic-live-power-226" / "syn-power-226.json"
    holdout.write_text("{깨진 holdout", encoding="utf-8")
    loaded = load_sessions(
        load_card("synthetic-live-power-226", root=root),
        root=root,
        case_ids=("syn-power-001",),
    )
    assert [session.session_id for session in loaded.sessions] == ["syn-power-001"]


@pytest.mark.parametrize(("phase", "holdout"), [("holdout_a", "a"), ("holdout_b", "b")])
def test_holdout_동시예약은_하나만_성공하고_차단도_기록한다(
    tmp_path: Path, phase: str, holdout: str
) -> None:
    path = tmp_path / "ledger.jsonl"
    with ProcessPoolExecutor(max_workers=4) as pool:
        outcomes = list(
            pool.map(
                _reservation,
                [str(path)] * 8,
                ["bundle"] * 8,
                ["a" * 64] * 8,
                [phase] * 8,
                [holdout] * 8,
            )
        )
    assert outcomes.count(True) == 1
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert sum(row["status"] == "reserved" for row in rows) == 1
    assert sum(row["status"] == "blocked" for row in rows) == 7


def test_holdout_a는_실패뒤에도_소진된다(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    assert _reservation(str(path), "bundle", "b" * 64, "holdout_a", "a")
    ledger = ExecutionLedger(path)
    ledger.append(
        ExecutionEntry(
            candidate_bundle="bundle",
            bundle_hash="b" * 64,
            experiment="app-600",
            lane="live.s1",
            phase="holdout_a",
            holdout="a",
            status=ExecutionStatus.FAILED.value,
            reason="cancelled",
        )
    )
    assert not _reservation(str(path), "bundle", "b" * 64, "holdout_a", "a")


async def test_runner의_두번째_holdout예약실패도_blocked로_남는다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = _workspace(tmp_path)
    experiment = _experiment(phase="holdout_a", holdout="a", max_cases=111)
    bundle = load_bundle(workspace.definitions / "app-600" / "candidate-bundle.yaml")
    assert workspace.execution_ledger is not None
    ledger = ExecutionLedger(workspace.execution_ledger)
    ledger.reserve(
        ExecutionEntry(
            candidate_bundle=bundle.candidate_bundle,
            bundle_hash=bundle_hash(bundle),
            experiment=experiment.name,
            lane="live.s1",
            phase="holdout_a",
            holdout="a",
            status=ExecutionStatus.RESERVED.value,
        )
    )
    monkeypatch.setattr(runner_module, "require_ready", lambda *args, **kwargs: None)
    with pytest.raises(AlreadyConsumedError):
        await runner_module.run_experiment(
            experiment,
            workspace,
            on=date(2026, 9, 15),
            settings=load_settings(DEFAULT_SETTINGS),
        )
    entries = ledger.entries(bundle.candidate_bundle, bundle_hash(bundle))
    assert [entry.status for entry in entries] == ["reserved", "blocked"]


async def test_runner는_예상밖_preflight_validation_error도_blocked로_남긴다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = _workspace(tmp_path)

    def invalid_preflight(*args: object, **kwargs: object) -> None:
        Experiment.model_validate({})

    monkeypatch.setattr(runner_module, "require_ready", invalid_preflight)
    with pytest.raises(ValidationError):
        await runner_module.run_experiment(
            _experiment(),
            workspace,
            on=date(2026, 9, 15),
            settings=load_settings(DEFAULT_SETTINGS),
        )
    assert workspace.execution_ledger is not None
    row = json.loads(workspace.execution_ledger.read_text(encoding="utf-8"))
    assert row["status"] == "blocked"
    assert "preflight ValidationError" in row["reason"]


async def test_runner는_git_preflight예외도_blocked로_남긴다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = _workspace(tmp_path)
    monkeypatch.setattr(
        "benchmarks.experiment.preflight.subprocess.run",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            subprocess.CalledProcessError(2, ["git", "status"])
        ),
    )
    with pytest.raises(subprocess.CalledProcessError):
        await run_experiment(
            _experiment(),
            workspace,
            on=date(2026, 9, 15),
            settings=load_settings(DEFAULT_SETTINGS),
        )
    assert workspace.execution_ledger is not None
    row = json.loads(workspace.execution_ledger.read_text(encoding="utf-8"))
    assert row["status"] == "blocked"
    assert "CalledProcessError" in row["reason"]


async def test_runner는_단가표_preflight예외도_blocked로_남긴다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = _workspace(tmp_path)
    settings = load_settings(DEFAULT_SETTINGS)
    workspace = replace(
        workspace,
        paid=PaidRun(settings.pricing.snapshot, tmp_path / "budget-ledger.jsonl"),
    )
    monkeypatch.setattr(
        "benchmarks.experiment.preflight.load_pricing",
        lambda *args, **kwargs: (_ for _ in ()).throw(ValueError("단가표 준비 실패")),
    )
    with pytest.raises(ValueError, match="단가표 준비 실패"):
        await run_experiment(
            _experiment(mode="record", max_usd="1"),
            workspace,
            on=date(2026, 9, 15),
            settings=settings,
        )
    assert workspace.execution_ledger is not None
    row = json.loads(workspace.execution_ledger.read_text(encoding="utf-8"))
    assert row["status"] == "blocked"
    assert "단가표 준비 실패" in row["reason"]


@pytest.mark.parametrize("failure_point", ["manifest", "prompt"])
async def test_runner는_예약뒤_준비실패를_failed로_남긴다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure_point: str
) -> None:
    workspace = _workspace(tmp_path)
    experiment = _experiment(phase="holdout_a", holdout="a", max_cases=111)
    monkeypatch.setattr(runner_module, "require_ready", lambda *args, **kwargs: None)
    if failure_point == "manifest":
        monkeypatch.setattr(
            runner_module,
            "code_revision",
            lambda *args, **kwargs: (_ for _ in ()).throw(OSError("manifest 준비 실패")),
        )
    else:
        monkeypatch.setattr(
            runner_module,
            "with_prompt_files",
            lambda *args, **kwargs: (_ for _ in ()).throw(ValueError("prompt 준비 실패")),
        )
    with pytest.raises((OSError, ValueError), match="준비 실패"):
        await runner_module.run_experiment(
            experiment,
            workspace,
            on=date(2026, 9, 15),
            settings=load_settings(DEFAULT_SETTINGS),
        )
    bundle = load_bundle(workspace.definitions / "app-600" / "candidate-bundle.yaml")
    assert workspace.execution_ledger is not None
    entries = ExecutionLedger(workspace.execution_ledger).entries(
        bundle.candidate_bundle, bundle_hash(bundle)
    )
    assert [entry.status for entry in entries] == ["reserved", "failed"]
    assert "준비 실패" in entries[-1].reason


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


def test_깨진_bundle의_차단시도도_unresolved로_남긴다(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    bundle_path = workspace.definitions / "app-600" / "candidate-bundle.yaml"
    bundle_path.write_text("not: [valid", encoding="utf-8")
    record_candidate_execution(
        _experiment(), workspace, ExecutionStatus.BLOCKED, reason="candidate bundle invalid"
    )
    assert workspace.execution_ledger is not None
    row = json.loads(workspace.execution_ledger.read_text(encoding="utf-8"))
    assert row["bundle_hash"] == "unresolved"
    assert row["status"] == "blocked"


async def test_runner는_request_changes를_실행전에_원장에_남긴다(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    experiment = _experiment()
    with pytest.raises(NotReadyError, match="REQUEST_CHANGES"):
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
    assert "REQUEST_CHANGES" in entries[0].reason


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


def test_output_schema는_실제_build_output_schema와_정확히_같다() -> None:
    schema = json.loads((_CANDIDATE / "output-schema.json").read_text(encoding="utf-8"))
    assert schema == output_schema_of(load_policies())
