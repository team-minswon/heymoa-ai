"""APP-600 후보가 승인·순서·노출 규칙을 건너뛰지 못하는지 검증합니다."""

import hashlib
import json
import re
import shutil
import subprocess
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError
from scripts.generate_app600_power_dataset import _case, _normalized_template

import benchmarks.experiment.runner as runner_module
import benchmarks.grading.claims.templates as templates_module
import benchmarks.grading.run as grading_module
from benchmarks.budget.ledger import Ledger
from benchmarks.budget.meter import Budget
from benchmarks.budget.pricing import load_pricing
from benchmarks.cassette.calls import RecordedCalls, ReplayedCalls
from benchmarks.datasets.card import load_card
from benchmarks.datasets.fingerprint import load_index_rows
from benchmarks.datasets.loading import load_sessions
from benchmarks.experiment.adapters import (
    ADAPTERS,
    CASE_LOADERS,
    register_candidate_case_selector,
)
from benchmarks.experiment.candidate_binding import output_schema_of, runtime_binding_of
from benchmarks.experiment.candidate_bundle import (
    bundle_hash,
    bundle_problems,
    load_bundle,
)
from benchmarks.experiment.candidate_evaluation import evaluation_binding_hash
from benchmarks.experiment.candidate_evidence import (
    CandidateRunBinding,
    MetricValues,
    validate_baseline,
    write_candidate_evidence,
    write_paired_baseline,
)
from benchmarks.experiment.candidate_lanes import LaneRegistration, register_lane
from benchmarks.experiment.candidate_partition import load_partition
from benchmarks.experiment.candidate_power import load_power_plan, power_at, power_problems
from benchmarks.experiment.candidate_sources import (
    discover_source_closure,
    runtime_source_dependencies,
)
from benchmarks.experiment.candidate_workflows import (
    CandidateWorkflowBinding,
    register_candidate_workflow_binding,
)
from benchmarks.experiment.definition import Experiment, Workflow, load_experiment
from benchmarks.experiment.design_review import load_review
from benchmarks.experiment.execution_ledger import (
    AlreadyConsumedError,
    ExecutionEntry,
    ExecutionLedger,
    ExecutionStatus,
)
from benchmarks.experiment.manifest import ExperimentRecord
from benchmarks.experiment.overrides import apply_overrides
from benchmarks.experiment.preflight import (
    NotReadyError,
    PaidRun,
    Workspace,
    problems_of,
    record_candidate_execution,
    reserve_candidate_holdout,
)
from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.experiment.runner import run_experiment
from benchmarks.grading.claims.judging import ClaimCounts
from benchmarks.grading.grades import (
    ClaimLog,
    ClaimRecord,
    GradeLog,
    GradeRecord,
    RuleCheckLog,
    RuleCheckRecord,
)
from benchmarks.grading.run import grade_folder
from benchmarks.live.expectations import load_expectations
from benchmarks.settings import DEFAULT_SETTINGS, load_settings
from heymoa.infrastructure.policies.loading import load_policies
from tests.paths import DATASETS, ROOT
from tests.unit.benchmarks.gateway import ToolRouteGateway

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
    """후보를 지금 코드에 다시 묶은 작업 공간입니다. 장치만 재고, 레포의 동결 기록과 코드의 차이는 안 봅니다.

    레포의 `app-600` 후보는 09-15 에 동결된 기록이라 코드가 바뀌면 해시가 어긋나고 지운 파일은
    복사할 수 없습니다. 그 차이는 preflight 가 막아야 할 실제 상황이지 이 장치 테스트의 전제가
    아닙니다.
    """
    definitions = tmp_path / "definitions"
    shutil.copytree(_CANDIDATE, definitions / "app-600")
    repo = tmp_path / "repo"
    _git("init", "-q", str(repo))
    manifest = _current_manifest(
        yaml.safe_load((_CANDIDATE / "source-manifest.yaml").read_text(encoding="utf-8"))
    )
    for item in manifest["files"]:
        target = repo / item["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / item["path"], target)
    _git("add", ".", cwd=repo)
    _git("commit", "-q", "-m", "x", cwd=repo)
    _refreeze(definitions / "app-600", manifest)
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


def _current_manifest(frozen: dict[str, Any]) -> dict[str, Any]:
    """동결 manifest 의 역할을 지금 코드에 맞춥니다. 없어진 파일은 빼고 새 closure 는 더합니다."""
    roles = {
        role: [path for path in paths if (ROOT / path).is_file()]
        for role, paths in frozen["roles"].items()
    }
    declared = {path for paths in roles.values() for path in paths}
    needed = {*discover_source_closure(ROOT), *runtime_source_dependencies(ROOT)}
    roles["import_closure"] = sorted({*roles["import_closure"], *(needed - declared)})
    paths = sorted({path for paths in roles.values() for path in paths})
    return {
        **frozen,
        "roles": roles,
        "files": [
            {"path": path, "sha256": hashlib.sha256((ROOT / path).read_bytes()).hexdigest()}
            for path in paths
        ],
    }


def _refreeze(bundle_root: Path, manifest: dict[str, Any]) -> None:
    """manifest 와 지금 코드의 runtime binding 으로 bundle 을 다시 묶고 검토의 bundle hash 를 다시 셉니다."""
    manifest_path = bundle_root / "source-manifest.yaml"
    manifest_path.write_text(
        yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    digest = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    bundle_path = bundle_root / "candidate-bundle.yaml"
    raw = yaml.safe_load(bundle_path.read_text(encoding="utf-8"))
    for artifact in raw["frozen_artifacts"]:
        if artifact["path"] == "source-manifest.yaml":
            artifact["sha256"] = digest
    definitions = bundle_root.parent
    policies, settings = load_policies(), load_settings(DEFAULT_SETTINGS)
    raw["runtime_binding"] = runtime_binding_of(
        _experiment(), definitions, policies, settings
    ).model_dump(mode="json")
    baseline_sha = runtime_binding_of(
        load_experiment(bundle_root / "baseline-definition.yaml"), definitions, policies, settings
    ).sha256
    frozen = load_bundle(bundle_path).evaluation
    evaluation = frozen.model_copy(
        update={
            "baseline": frozen.baseline.model_copy(update={"runtime_binding_sha256": baseline_sha})
        }
    )
    identity = evaluation_binding_hash(evaluation)
    raw["evaluation"]["baseline"]["runtime_binding_sha256"] = baseline_sha
    raw["evaluation"]["comparison_identity"] = identity
    plan = bundle_root / "phase-plan.yaml"
    plan.write_text(
        plan.read_text(encoding="utf-8").replace(frozen.comparison_identity, identity),
        encoding="utf-8",
    )
    for artifact in raw["frozen_artifacts"]:
        if artifact["path"] == "phase-plan.yaml":
            artifact["sha256"] = hashlib.sha256(plan.read_bytes()).hexdigest()
    bundle_path.write_text(
        yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    review_path = bundle_root / "design-review.yaml"
    review = yaml.safe_load(review_path.read_text(encoding="utf-8"))
    review["bundle_hash"] = bundle_hash(load_bundle(bundle_path))
    review_path.write_text(
        yaml.safe_dump(review, allow_unicode=True, sort_keys=False), encoding="utf-8"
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
            {
                "name": "candidate",
                "prompts": {"live/candidate": "app-600/compiled-prompt.md"},
                "overrides": {
                    "live.context.output_format": "candidate",
                    "live.context.prompt": "live/candidate",
                },
            }
        ],
        "candidate_bundle": "app-600/candidate-bundle.yaml",
        "design_review": "app-600/design-review.yaml",
        "experimental_lane": "live.s1",
        "phase": "smoke_1",
        "max_cases": 1,
    }
    values.update(overrides)
    return Experiment.model_validate(values)


def _holdout_experiment(workspace: Workspace, part: str = "a", **overrides: object) -> Experiment:
    bundle = load_bundle(workspace.definitions / "app-600" / "candidate-bundle.yaml")
    baseline = bundle.evaluation.baseline
    baseline_reference = baseline.model_dump(
        mode="json",
        exclude={"definition_artifact", "base_code_rev", "require_clean_descendant"},
    ) | {"code_rev": _baseline_revision(bundle)}
    values: dict[str, object] = {
        "kind": "comparison",
        "baseline": baseline_reference,
        "criteria": bundle.evaluation.criteria.model_dump(mode="json"),
        "comparison_identity": bundle.evaluation.comparison_identity,
        "phase": f"holdout_{part}",
        "holdout": part,
        "max_cases": 111,
    }
    values.update(overrides)
    return _experiment(**values)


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
        "expectation",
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


def _holdout_case_ids(bundle: object, part: str = "a") -> tuple[str, ...]:
    loaded = load_bundle(_CANDIDATE / "candidate-bundle.yaml")
    partition = load_partition(_CANDIDATE / loaded.dataset.partition_artifact)
    return tuple(case.case_id for case in partition.groups[f"holdout_{part}"])


def _baseline_revision(bundle: Any) -> str:
    base = bundle.evaluation.baseline.base_code_rev
    return f"{base}{'0' * (40 - len(base))}"


async def _write_baseline(workspace: Workspace) -> None:
    bundle = load_bundle(workspace.definitions / "app-600" / "candidate-bundle.yaml")
    baseline = bundle.evaluation.baseline
    folder = workspace.results / baseline.run
    folder.mkdir(parents=True)
    ExperimentFolder(folder).open(
        load_experiment(workspace.definitions / "app-600" / baseline.definition_artifact)
    )
    binding = _run_binding(workspace, baseline.runtime_binding_sha256)
    await _write_trusted_run(
        folder,
        binding,
        correct=lambda index: index >= 18,
        code_rev=_baseline_revision(bundle),
    )
    write_paired_baseline(folder)


async def _write_candidate_evidence(
    workspace: Workspace, *, measurement_overrides: dict[str, int] | None = None
) -> tuple[str, Path]:
    bundle = load_bundle(workspace.definitions / "app-600" / "candidate-bundle.yaml")
    case_ids = _holdout_case_ids(bundle)
    await _write_baseline(workspace)
    run = "e001-app-600-holdout-a"
    folder = workspace.results / run
    ExperimentFolder(folder).open(_holdout_experiment(workspace, "a"))
    binding = _run_binding(workspace, bundle.runtime_binding.sha256)
    await _write_trusted_run(
        folder,
        binding,
        correct=lambda index: index < 18 or index >= 22,
        quality_overrides=measurement_overrides,
    )
    evidence = write_candidate_evidence(
        folder,
        bundle_hash=bundle_hash(bundle),
        case_ids=case_ids,
        evaluation=bundle.evaluation,
    )
    return run, evidence


def _run_binding(workspace: Workspace, runtime_sha: str) -> CandidateRunBinding:
    bundle = load_bundle(workspace.definitions / "app-600" / "candidate-bundle.yaml")
    partition = load_partition(
        workspace.definitions / "app-600" / bundle.dataset.partition_artifact
    )
    cases = partition.groups["holdout_a"]
    index = load_index_rows(
        load_card(bundle.dataset.name, root=workspace.datasets), root=workspace.datasets
    )
    evaluation = bundle.evaluation
    return CandidateRunBinding(
        workflow=Workflow.LIVE,
        bundle_hash=bundle_hash(bundle),
        comparison_identity=evaluation.comparison_identity,
        phase="holdout_a",
        runtime_binding_sha256=runtime_sha,
        case_ids=tuple(case.case_id for case in cases),
        case_content_shas={case.case_id: str(index[case.case_id]["content_sha"]) for case in cases},
        expectation_sha256={case.case_id: case.expectation_sha256 for case in cases},
        rubric=evaluation.rubric,
        rubric_sha256=evaluation.rubric_sha256,
        judge=evaluation.judge,
        judge_settings_sha256=evaluation.judge_settings_sha256,
        claim_judge=evaluation.claim_judge,
        claim_judge_settings_sha256=evaluation.claim_judge_settings_sha256,
        grading_settings_sha256=evaluation.grading_settings_sha256,
        live_context_lines=evaluation.live_context_lines,
        scale_sha256=evaluation.scale_sha256,
        claim_prompt_hashes=evaluation.claim_prompt_hashes,
    )


async def _write_trusted_run(
    folder: Path,
    binding: CandidateRunBinding,
    *,
    correct: Any,
    code_rev: str = "f" * 40,
    quality_overrides: dict[str, int] | None = None,
) -> None:
    folder.mkdir(parents=True, exist_ok=True)  # noqa: ASYNC240 — 로컬 fixture 준비입니다.
    expectations = load_expectations(
        DATASETS / "samples/synthetic-live-power-226/expect", binding.case_ids
    )
    rows = [_oracle_row(case_id, expectations[case_id]) for case_id in binding.case_ids]
    if quality_overrides and quality_overrides.get("schema_failures"):
        rows[0]["batches"][0]["drops"] = 1
    if quality_overrides and quality_overrides.get("safety_failures"):
        rows[0]["batches"][0]["changes"].append(_unexpected_change())
        rows[0]["batches"][0]["raw_delta_count"] += 1
    (folder / "records.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )
    content_shas: dict[str, str | None] = dict(binding.case_content_shas)
    product_keys = [hashlib.sha256(case_id.encode()).hexdigest() for case_id in binding.case_ids]
    ExperimentRecord(
        folder.name,
        2,
        "baseline" if "baseline" in folder.name else "comparison",
        "live",
        "prompt",
        "synthetic-live-power-226",
        "record",
        len(binding.case_ids),
        code_rev=code_rev,
        case_content_shas=content_shas,
        actual=len(binding.case_ids),
        candidate_binding=binding.model_dump(mode="json"),
        runtime_binding_sha256=binding.runtime_binding_sha256,
        cassette_hash="f" * 64,
        cassette_keys=product_keys,
        served=[{"model": "fixture-product", "provider": "local"}],
        usage={
            "product": {
                "calls": len(binding.case_ids),
                "unreadable_calls": 0,
                "input_tokens": 100 * len(binding.case_ids),
                "cache_read_tokens": 20 * len(binding.case_ids),
                "calls_without_actual": 0,
                "actual_usd": "1.11",
            }
        },
        claim_judge_model=binding.claim_judge,
        claim_prompt_hashes=binding.claim_prompt_hashes,
        finished_at="2026-09-15T01:00:00Z",
    ).write(folder)
    grades: list[dict[str, object]] = [
        {
            "grade": 5 if correct(index) else 3,
            "fix_tag": "없음" if correct(index) else "근거",
            "reason": "동결 fixture를 판정했습니다",
            "safety_failure": False,
            "schema_failure": False,
            "korean_s1": int((quality_overrides or {}).get("korean_s1", 0)) if index == 0 else 0,
            "korean_s2": int((quality_overrides or {}).get("korean_s2", 2)) if index == 0 else 2,
            "content_preservation_failure": bool(
                (quality_overrides or {}).get("content_preservation_failures", 0)
            )
            if index == 0
            else False,
        }
        for index, row in enumerate(rows)
        for _ in row["batches"]
    ]
    claims: list[dict[str, object]] = [
        {
            "claims": [
                {
                    "text": "검증된 주장",
                    "kind": "결정",
                    "origins": [{"source_id": "change-1", "positions": [1]}],
                    "merge_reason": None,
                }
            ],
            "empty_reason": None,
        }
    ]
    labels: list[dict[str, object]] = [
        {
            "reason": "인용을 확인했습니다",
            "status": "판정함",
            "label": "인용이 뒷받침함",
            "evidence_numbers": [1],
        }
    ]
    gateway = ToolRouteGateway(
        {"Judgment": grades, "ClaimDecomposition": claims, "ClaimLabel": labels}
    )
    settings = load_settings(DEFAULT_SETTINGS)
    budget = Budget(
        Decimal("100"),
        load_pricing(ROOT / settings.pricing.snapshot),
        Ledger(folder / "judge-budget.jsonl"),
    )
    await grade_folder(
        folder,
        DATASETS,
        settings=settings,
        budget=budget,
        calls=RecordedCalls(lambda: gateway),
    )


def _oracle_row(case_id: str, expectation: Any) -> dict[str, Any]:
    """동결 expectation을 실제 rule layer가 대조할 수 있는 로컬 grader fixture입니다."""
    ids = {event.proposal_id: f"out-{event.proposal_id}" for event in expectation.events}
    ids.update({final.proposal_id: f"out-{final.proposal_id}" for final in expectation.final})
    content: dict[str, str] = {}
    batches = []
    for sequence in dict.fromkeys(event.at_sequence for event in expectation.events):
        changes = []
        for event in (item for item in expectation.events if item.at_sequence == sequence):
            rendered = " ".join(event.must_mention)
            citations = [
                {"utterance": {"sequence": item.sequence}, "role": item.role.value}
                for item in event.citations
            ]
            target = {
                "id": ids[event.proposal_id],
                "content": content.get(event.proposal_id, rendered),
            }
            results = [
                {
                    "kind": answer.kind.value,
                    "content": " ".join(answer.must_mention),
                    "citations": [
                        {"utterance": {"sequence": item.sequence}, "role": item.role.value}
                        for item in answer.citations
                    ],
                }
                for answer in event.results
            ]
            proposal_ids = [
                ids[event.proposal_id],
                *(ids[item.proposal_id] for item in event.results),
            ]
            changes.append(
                {
                    "operation": event.operation.value,
                    "kind": event.kind.value,
                    "content": rendered,
                    "target": target,
                    "citations": citations,
                    "results": results,
                    "proposal_ids": proposal_ids,
                }
            )
            content[event.proposal_id] = rendered
            content.update(
                {answer.proposal_id: " ".join(answer.must_mention) for answer in event.results}
            )
        batches.append(
            {
                "from": sequence,
                "to": sequence,
                "changes": changes,
                "drops": 0,
                "raw_delta_count": len(changes),
                "proposals": [],
            }
        )
    final = [
        {
            "id": ids[item.proposal_id],
            "kind": item.kind.value,
            "content": " ".join(item.must_mention),
            "close_reason": item.close_reason.value if item.close_reason else None,
        }
        for item in expectation.final
    ]
    batches[-1]["proposals"] = final
    return {
        "condition": "candidate",
        "case_id": case_id,
        "workflow": "live",
        "ok": True,
        "productive_latency_ms": 100.0,
        "batches": batches,
        "ledger": {"approximate": True, "fed": True},
    }


def _unexpected_change() -> dict[str, Any]:
    return {
        "operation": "CREATE",
        "kind": "INSIGHT",
        "content": "기대값에 없는 산출",
        "target": None,
        "citations": [{"utterance": {"sequence": 1}, "role": "SUPPORTS"}],
        "results": [],
        "proposal_ids": ["unexpected"],
    }


def _write_ungraded_candidate_run(workspace: Workspace) -> tuple[str, CandidateRunBinding]:
    """채점 입력 TOCTOU 테스트가 쓰는 runner 완료 직후 상태입니다."""
    bundle = load_bundle(workspace.definitions / "app-600" / "candidate-bundle.yaml")
    run = "e001-app-600-holdout-a-ungraded"
    folder = workspace.results / run
    ExperimentFolder(folder).open(_holdout_experiment(workspace, "a"))
    binding = _run_binding(workspace, bundle.runtime_binding.sha256)
    rows = [
        {
            "condition": "candidate",
            "case_id": case_id,
            "workflow": "live",
            "ok": True,
            "productive_latency_ms": 100.0,
        }
        for case_id in binding.case_ids
    ]
    (folder / "records.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )
    ExperimentRecord(
        folder.name,
        1,
        "comparison",
        "live",
        "prompt",
        "synthetic-live-power-226",
        "record",
        len(binding.case_ids),
        code_rev="f" * 40,
        case_content_shas=dict(binding.case_content_shas),
        actual=len(binding.case_ids),
        candidate_binding=binding.model_dump(mode="json"),
        runtime_binding_sha256=binding.runtime_binding_sha256,
        finished_at="2026-09-15T01:00:00Z",
    ).write(folder)
    return run, binding


def _write_trusted_grading(
    folder: Path,
    binding: CandidateRunBinding,
    correct: Any,
    quality_overrides: dict[str, int] | None = None,
) -> None:
    grade_log, rule_log, claim_log = GradeLog(folder), RuleCheckLog(folder), ClaimLog(folder)
    for log in (grade_log, rule_log, claim_log):
        log.reset()
    overrides = quality_overrides or {}
    for index, case_id in enumerate(binding.case_ids):
        quality: dict[str, Any] = {
            "safety_failure": False,
            "schema_failure": False,
            "korean_s1": 0,
            "korean_s2": 2,
            "content_preservation_failure": False,
        }
        if index == 0:
            aliases = {
                "safety_failures": "safety_failure",
                "schema_failures": "schema_failure",
                "content_preservation_failures": "content_preservation_failure",
            }
            quality.update({aliases.get(key, key): value for key, value in overrides.items()})
        grade_log.append(
            GradeRecord(
                "candidate",
                case_id,
                "batch-1",
                binding.rubric,
                5 if correct(index) else 3,
                "없음" if correct(index) else "근거",
                "구조화 판정",
                **quality,
            )
        )
        rule_log.append(
            RuleCheckRecord("candidate", case_id, "EVENT", "case", "satisfied", "", False)
        )
        claim_log.append(
            ClaimRecord(
                "candidate",
                case_id,
                "batch-1",
                "label",
                "candidate",
                "claim-1",
                "검증된 주장",
                "판정함",
                "",
                {"label": "인용이 뒷받침함"},
                {},
                True,
            )
        )
    (folder / "grading.json").write_text(
        json.dumps(
            {
                "judge_model": binding.judge,
                "rubric": binding.rubric,
                "graded": len(binding.case_ids),
                "missing": 0,
                "stopped_by": "",
                "claims": {"judged": len(binding.case_ids), "missing": 0},
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )


def test_레포의_candidate_bundle_hash와_frozen_artifact가_일치한다() -> None:
    path = _CANDIDATE / "candidate-bundle.yaml"
    bundle = load_bundle(path)
    review = yaml.safe_load((_CANDIDATE / "design-review.yaml").read_text(encoding="utf-8"))
    assert bundle_problems(bundle, path.parent) == ()
    assert bundle_hash(bundle) == review["bundle_hash"]


async def test_paired_baseline은_정상_runner_binding으로_생성하고_검증한다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = _workspace(tmp_path)
    _approve(workspace)
    settings = load_settings(DEFAULT_SETTINGS)
    workspace = replace(
        workspace,
        paid=PaidRun(settings.pricing.snapshot, tmp_path / "budget-ledger.jsonl"),
    )
    experiment = load_experiment(workspace.definitions / "app-600/baseline-definition.yaml")
    bundle = load_bundle(workspace.definitions / "app-600/candidate-bundle.yaml")

    class BaselineAdapter:
        async def rows(self, cases: Any, run: Any) -> Any:
            for case_id, _ in cases.cases:
                yield {
                    "condition": run.condition,
                    "case_id": case_id,
                    "workflow": "live",
                    "ok": True,
                    "productive_latency_ms": 100.0,
                }

    monkeypatch.setattr(runner_module, "candidate_adapter_for", lambda *args: BaselineAdapter())
    monkeypatch.setattr(runner_module, "require_ready", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        runner_module,
        "usage_of",
        lambda *args: {
            "product": {
                "calls": 111,
                "unreadable_calls": 0,
                "input_tokens": 11100,
                "cache_read_tokens": 2220,
                "calls_without_actual": 0,
                "actual_usd": "1.11",
            }
        },
    )
    outcome = await run_experiment(experiment, workspace, on=date(2026, 9, 15), settings=settings)
    binding = CandidateRunBinding.model_validate(outcome.record.candidate_binding)
    assert len(outcome.record.code_rev) == 40
    assert outcome.record.code_dirty is False
    assert binding.runtime_binding_sha256 == bundle.evaluation.baseline.runtime_binding_sha256
    await _write_trusted_run(
        outcome.directory.folder,
        binding,
        correct=lambda _: True,
        code_rev=outcome.record.code_rev,
    )
    artifact = write_paired_baseline(outcome.directory.folder)
    assert artifact.parent.name == bundle.evaluation.baseline.run
    assert (
        validate_baseline(
            artifact,
            bundle_hash=bundle_hash(bundle),
            comparison_identity=bundle.evaluation.comparison_identity,
            run=bundle.evaluation.baseline.run,
            code_rev=outcome.record.code_rev,
            runtime_binding_sha256=bundle.evaluation.baseline.runtime_binding_sha256,
            case_ids=_holdout_case_ids(bundle),
        )
        == ()
    )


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


def _edit_label(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lane: str, edited: str) -> None:
    """판정 프롬프트 폴더를 복사해 `label.md` 의 `lane` 근거 범위 문장을 바꾼 것으로 읽게 합니다."""
    prompts = tmp_path / "prompts"
    shutil.copytree(templates_module._PROMPTS, prompts)
    label = prompts / "label.md"
    text = label.read_text(encoding="utf-8")
    line = next(line for line in text.splitlines() if line.startswith(f"- {lane}: "))
    label.write_text(text.replace(line, f'- {lane}: "{edited}"'), encoding="utf-8")
    monkeypatch.setattr(templates_module, "_PROMPTS", prompts)
    monkeypatch.setattr(templates_module, "_KIND_DESCRIPTIONS", prompts / "relation-kinds.yaml")


def test_다른_lane_의_근거_범위_문장만_고치면_claim_prompt_binding이_그대로다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = _workspace(tmp_path)
    _approve(workspace)
    _edit_label(tmp_path, monkeypatch, "채팅", "근거는 고친 문장입니다.")
    assert not any(
        "claim prompt" in problem for problem in _candidate_problems(_experiment(), workspace)
    )


def test_묶은_lane_의_근거_범위_문장을_고치면_claim_prompt_binding이_막는다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = _workspace(tmp_path)
    _approve(workspace)
    _edit_label(tmp_path, monkeypatch, "실시간 배치", "근거는 고친 문장입니다.")
    assert any(
        "claim prompt" in problem for problem in _candidate_problems(_experiment(), workspace)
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
    assert any("workflow별 BenchmarkSettings" in problem for problem in failures)


def test_candidate_workflow와_lane은_relations_callback으로_확장할수있다() -> None:
    register_candidate_case_selector(
        Workflow.MEETING_RELATION,
        lambda dataset, root, case_ids, expected_sha256: replace(
            CASE_LOADERS[Workflow.MEETING_RELATION](dataset, root),
            cases=tuple(
                item
                for item in CASE_LOADERS[Workflow.MEETING_RELATION](dataset, root).cases
                if item[0] in case_ids
            ),
        ),
    )
    register_candidate_workflow_binding(
        Workflow.MEETING_RELATION,
        CandidateWorkflowBinding(
            settings_of=lambda settings: settings.grading.model_dump(mode="json"),
            output_schema_of=lambda policies: {"type": "object", "additionalProperties": False},
            policy_state_of=lambda policies: policies.meeting_analysis.relation_refine.model_dump(
                mode="json"
            ),
            model_state_of=lambda policies: policies.meeting_analysis.relation_refine.model_dump(
                mode="json"
            ),
            prompt_names_of=lambda policies: (policies.meeting_analysis.relation_refine.prompt,),
        ),
    )
    register_lane(
        "meeting.relations.extension-test",
        LaneRegistration(
            Workflow.MEETING_RELATION,
            ADAPTERS[Workflow.MEETING_RELATION],
            "APP-601이 소유할 relations lane 등록 확장점",
        ),
    )
    experiment = _experiment(
        workflow="meeting_relation",
        experimental_lane="meeting.relations.extension-test",
        conditions=[
            {
                "name": "candidate",
                "prompts": {"meeting/relation-refine": "app-600/compiled-prompt.md"},
            }
        ],
    )

    binding = runtime_binding_of(
        experiment,
        ROOT / "benchmarks/experiment/candidates",
        load_policies(),
        load_settings(DEFAULT_SETTINGS),
    )

    assert binding.workflow is Workflow.MEETING_RELATION
    assert binding.lane_implementation.name == "meeting.relations.extension-test"
    assert set(binding.conditions[0].prompt_hashes) == {"meeting/relation-refine"}
    assert binding.benchmark_settings == load_settings(DEFAULT_SETTINGS).grading.model_dump(
        mode="json"
    )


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


def test_smoke_4만_끝난_probe는_holdout_a에_들어가지_못한다(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _approve(workspace)
    bundle = load_bundle(workspace.definitions / "app-600" / "candidate-bundle.yaml")
    ledger = ExecutionLedger(workspace.execution_ledger)  # type: ignore[arg-type]
    ledger.append(
        ExecutionEntry(
            candidate_bundle=bundle.candidate_bundle,
            bundle_hash=bundle_hash(bundle),
            experiment="app-600",
            lane="live.s1",
            phase="smoke_4",
            holdout="none",
            status="finished",
        )
    )
    problems = _candidate_problems(
        _experiment(phase="holdout_a", holdout="a", max_cases=111), workspace
    )
    assert any("kind=comparison" in problem for problem in problems)
    assert any("paired baseline" in problem for problem in problems)
    assert any("동결된 criteria" in problem for problem in problems)


async def test_holdout_b는_a의_provisional_adopt_판정전까지_막힌다(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _approve(workspace)
    bundle = load_bundle(workspace.definitions / "app-600" / "candidate-bundle.yaml")
    assert workspace.execution_ledger is not None
    ledger = ExecutionLedger(workspace.execution_ledger)
    run, evidence = await _write_candidate_evidence(workspace)
    for phase in ("smoke_1", "smoke_2", "smoke_4", "holdout_a"):
        ledger.append(
            ExecutionEntry(
                candidate_bundle=bundle.candidate_bundle,
                bundle_hash=bundle_hash(bundle),
                experiment="app-600",
                lane="live.s1",
                phase=phase,
                holdout="a" if phase == "holdout_a" else "none",
                status="finished",
                run=run if phase == "holdout_a" else "",
            )
        )
    assert any(
        "holdout A 판정 전" in problem
        for problem in _candidate_problems(_holdout_experiment(workspace, "b"), workspace)
    )
    ledger.decide_holdout_a(
        ExecutionEntry(
            candidate_bundle=bundle.candidate_bundle,
            bundle_hash=bundle_hash(bundle),
            experiment="app-600",
            lane="live.s1",
            phase="holdout_a",
            holdout="a",
            status=ExecutionStatus.PROVISIONAL_ADOPT.value,
            run=run,
            comparison_identity=bundle.evaluation.comparison_identity,
            evidence_sha256=hashlib.sha256(evidence.read_bytes()).hexdigest(),
            evidence_path=f"{run}/{evidence.name}",
        ),
        results=workspace.results,
        evaluation=bundle.evaluation,
        case_ids=_holdout_case_ids(bundle),
    )
    assert not any(
        "holdout A 판정" in problem
        for problem in _candidate_problems(_holdout_experiment(workspace, "b"), workspace)
    )


async def test_holdout_a_redesign_required는_현재_bundle의_b를_열지_않는다(
    tmp_path: Path,
) -> None:
    workspace = _workspace(tmp_path)
    _approve(workspace)
    bundle = load_bundle(workspace.definitions / "app-600" / "candidate-bundle.yaml")
    assert workspace.execution_ledger is not None
    ledger = ExecutionLedger(workspace.execution_ledger)
    run, evidence = await _write_candidate_evidence(
        workspace, measurement_overrides={"safety_failures": 1}
    )
    ledger.append(
        ExecutionEntry(
            candidate_bundle=bundle.candidate_bundle,
            bundle_hash=bundle_hash(bundle),
            experiment="app-600",
            lane="live.s1",
            phase="holdout_a",
            holdout="a",
            status="finished",
            run=run,
        )
    )
    ledger.decide_holdout_a(
        ExecutionEntry(
            candidate_bundle=bundle.candidate_bundle,
            bundle_hash=bundle_hash(bundle),
            experiment="app-600",
            lane="live.s1",
            phase="holdout_a",
            holdout="a",
            status=ExecutionStatus.REDESIGN_REQUIRED.value,
            run=run,
            comparison_identity=bundle.evaluation.comparison_identity,
            evidence_sha256=hashlib.sha256(evidence.read_bytes()).hexdigest(),
            evidence_path=f"{run}/{evidence.name}",
        ),
        results=workspace.results,
        evaluation=bundle.evaluation,
        case_ids=_holdout_case_ids(bundle),
    )
    assert any(
        "redesign_required" in problem
        for problem in _candidate_problems(_holdout_experiment(workspace, "b"), workspace)
    )


def test_holdout_a_판정은_비교identity와_evidence_sha를_요구한다(tmp_path: Path) -> None:
    bundle = load_bundle(_CANDIDATE / "candidate-bundle.yaml")
    ledger = ExecutionLedger(tmp_path / "ledger.jsonl")
    ledger.append(
        ExecutionEntry(
            candidate_bundle="bundle",
            bundle_hash="b" * 64,
            experiment="app-600",
            lane="live.s1",
            phase="holdout_a",
            holdout="a",
            status="finished",
        )
    )
    with pytest.raises(ValueError, match="evidence SHA"):
        ledger.decide_holdout_a(
            ExecutionEntry(
                candidate_bundle="bundle",
                bundle_hash="b" * 64,
                experiment="app-600",
                lane="live.s1",
                phase="holdout_a",
                holdout="a",
                status=ExecutionStatus.PROVISIONAL_ADOPT.value,
            ),
            results=tmp_path,
            evaluation=bundle.evaluation,
            case_ids=_holdout_case_ids(bundle),
        )


async def test_holdout_a_판정은_실패threshold를_채택status로_위조하지_못한다(
    tmp_path: Path,
) -> None:
    workspace = _workspace(tmp_path)
    bundle = load_bundle(workspace.definitions / "app-600" / "candidate-bundle.yaml")
    run, evidence = await _write_candidate_evidence(
        workspace, measurement_overrides={"korean_s1": 1}
    )
    assert workspace.execution_ledger is not None
    ledger = ExecutionLedger(workspace.execution_ledger)
    ledger.append(
        ExecutionEntry(
            candidate_bundle=bundle.candidate_bundle,
            bundle_hash=bundle_hash(bundle),
            experiment="app-600",
            lane="live.s1",
            phase="holdout_a",
            holdout="a",
            status="finished",
            run=run,
        )
    )
    with pytest.raises(ValueError, match="threshold 결과"):
        ledger.decide_holdout_a(
            ExecutionEntry(
                candidate_bundle=bundle.candidate_bundle,
                bundle_hash=bundle_hash(bundle),
                experiment="app-600",
                lane="live.s1",
                phase="holdout_a",
                holdout="a",
                status=ExecutionStatus.PROVISIONAL_ADOPT.value,
                run=run,
                comparison_identity=bundle.evaluation.comparison_identity,
                evidence_sha256=hashlib.sha256(evidence.read_bytes()).hexdigest(),
                evidence_path=f"{run}/{evidence.name}",
            ),
            results=workspace.results,
            evaluation=bundle.evaluation,
            case_ids=_holdout_case_ids(bundle),
        )


async def test_evidence는_caller가_주입한_all_pass_metric을_신뢰하지_않는다(
    tmp_path: Path,
) -> None:
    workspace = _workspace(tmp_path)
    bundle = load_bundle(workspace.definitions / "app-600" / "candidate-bundle.yaml")
    run, evidence = await _write_candidate_evidence(
        workspace, measurement_overrides={"korean_s1": 1}
    )
    forged = json.loads(evidence.read_text(encoding="utf-8"))
    forged["metrics"]["korean_s1"] = 0.0
    for threshold in forged["thresholds"]:
        if threshold["metric"] == "korean_s1":
            threshold["actual"] = 0.0
            threshold["passed"] = True
    evidence.write_text(
        json.dumps(forged, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    ledger = ExecutionLedger(workspace.execution_ledger)  # type: ignore[arg-type]
    ledger.append(
        ExecutionEntry(
            candidate_bundle=bundle.candidate_bundle,
            bundle_hash=bundle_hash(bundle),
            experiment="app-600",
            lane="live.s1",
            phase="holdout_a",
            holdout="a",
            status="finished",
            run=run,
        )
    )
    with pytest.raises(ValueError, match="원시 결과·grading·usage"):
        ledger.decide_holdout_a(
            ExecutionEntry(
                candidate_bundle=bundle.candidate_bundle,
                bundle_hash=bundle_hash(bundle),
                experiment="app-600",
                lane="live.s1",
                phase="holdout_a",
                holdout="a",
                status=ExecutionStatus.PROVISIONAL_ADOPT.value,
                run=run,
                comparison_identity=bundle.evaluation.comparison_identity,
                evidence_sha256=hashlib.sha256(evidence.read_bytes()).hexdigest(),
                evidence_path=f"{run}/{evidence.name}",
            ),
            results=workspace.results,
            evaluation=bundle.evaluation,
            case_ids=_holdout_case_ids(bundle),
        )

    all_pass = MetricValues.model_validate(forged["metrics"])
    with pytest.raises(TypeError, match="metrics"):
        write_candidate_evidence(  # type: ignore[call-arg]
            workspace.results / run,
            bundle_hash=bundle_hash(bundle),
            case_ids=_holdout_case_ids(bundle),
            evaluation=bundle.evaluation,
            metrics=all_pass,
        )


async def test_evidence는_빈_채점산출물로_생성하지_않는다(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    bundle = load_bundle(workspace.definitions / "app-600" / "candidate-bundle.yaml")
    run, _ = await _write_candidate_evidence(workspace)
    folder = workspace.results / run
    for name in ("claims.jsonl", "grades.jsonl", "rule-checks.jsonl"):
        (folder / name).write_text("", encoding="utf-8")
    receipt = json.loads((folder / "candidate-grading.json").read_text(encoding="utf-8"))
    for name in ("claims.jsonl", "grades.jsonl", "rule-checks.jsonl"):
        receipt["artifact_sha256"][name] = hashlib.sha256((folder / name).read_bytes()).hexdigest()
    (folder / "candidate-grading.json").write_text(
        json.dumps(receipt, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="grader receipt|빈 grades"):
        write_candidate_evidence(
            folder,
            bundle_hash=bundle_hash(bundle),
            case_ids=_holdout_case_ids(bundle),
            evaluation=bundle.evaluation,
        )


def test_fixture가_case당_grade_rule_label만_직접쓰면_evidence를_생성하지_않는다(
    tmp_path: Path,
) -> None:
    workspace = _workspace(tmp_path)
    bundle = load_bundle(workspace.definitions / "app-600" / "candidate-bundle.yaml")
    binding = _run_binding(workspace, bundle.runtime_binding.sha256)
    folder = workspace.results / "direct-fixture-attack"
    folder.mkdir(parents=True)
    _write_trusted_grading(folder, binding, lambda _: True)
    for name in ("manifest.json", "records.jsonl"):
        (folder / name).write_text("{}\n", encoding="utf-8")
    artifact_names = (
        "claims.jsonl",
        "grades.jsonl",
        "grading.json",
        "manifest.json",
        "records.jsonl",
        "rule-checks.jsonl",
    )
    forged = {
        "schema_version": 1,
        "binding": binding.model_dump(mode="json"),
        "artifact_sha256": {
            name: hashlib.sha256((folder / name).read_bytes()).hexdigest()
            for name in artifact_names
        },
    }
    (folder / "candidate-grading.json").write_text(
        json.dumps(forged, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    with pytest.raises(ValidationError, match="producer_receipt"):
        write_candidate_evidence(
            folder,
            bundle_hash=bundle_hash(bundle),
            case_ids=binding.case_ids,
            evaluation=bundle.evaluation,
        )


async def test_holdout_a_판정은_다른_finished_run과_결과bytes를_거절한다(
    tmp_path: Path,
) -> None:
    workspace = _workspace(tmp_path)
    bundle = load_bundle(workspace.definitions / "app-600" / "candidate-bundle.yaml")
    run, evidence = await _write_candidate_evidence(workspace)
    (workspace.results / run / "records.jsonl").write_text("{}\n", encoding="utf-8")
    assert workspace.execution_ledger is not None
    ledger = ExecutionLedger(workspace.execution_ledger)
    ledger.append(
        ExecutionEntry(
            candidate_bundle=bundle.candidate_bundle,
            bundle_hash=bundle_hash(bundle),
            experiment="app-600",
            lane="live.s1",
            phase="holdout_a",
            holdout="a",
            status="finished",
            run="different-run",
        )
    )
    with pytest.raises(ValueError, match="artifact SHA"):
        ledger.decide_holdout_a(
            ExecutionEntry(
                candidate_bundle=bundle.candidate_bundle,
                bundle_hash=bundle_hash(bundle),
                experiment="app-600",
                lane="live.s1",
                phase="holdout_a",
                holdout="a",
                status=ExecutionStatus.PROVISIONAL_ADOPT.value,
                run=run,
                comparison_identity=bundle.evaluation.comparison_identity,
                evidence_sha256=hashlib.sha256(evidence.read_bytes()).hexdigest(),
                evidence_path=f"{run}/{evidence.name}",
            ),
            results=workspace.results,
            evaluation=bundle.evaluation,
            case_ids=_holdout_case_ids(bundle),
        )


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


def test_phase_plan의_comparison_identity가_bundle과_다르면_막는다(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    bundle_path = workspace.definitions / "app-600" / "candidate-bundle.yaml"
    plan_path = workspace.definitions / "app-600" / "phase-plan.yaml"
    plan = yaml.safe_load(plan_path.read_text(encoding="utf-8"))
    plan["holdout_evaluation"]["comparison_identity"] = "0" * 64
    plan_path.write_text(yaml.safe_dump(plan, allow_unicode=True), encoding="utf-8")
    frozen = yaml.safe_load(bundle_path.read_text(encoding="utf-8"))
    for artifact in frozen["frozen_artifacts"]:
        if artifact["path"] == "phase-plan.yaml":
            artifact["sha256"] = hashlib.sha256(plan_path.read_bytes()).hexdigest()
    bundle_path.write_text(yaml.safe_dump(frozen, allow_unicode=True), encoding="utf-8")

    assert any(
        "phase plan의 comparison identity" in problem
        for problem in bundle_problems(load_bundle(bundle_path), plan_path.parent)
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
    assert len({case.scenario_family for case in cases}) == 226
    assert len({case.normalized_template_sha256 for case in cases}) == 226
    assert len({case.semantic_structure_sha256 for case in cases}) == 226


def test_holdout_a_b는_normalized_template과_family가_겹치지_않는다() -> None:
    bundle = load_bundle(_CANDIDATE / "candidate-bundle.yaml")
    partition = load_partition(_CANDIDATE / bundle.dataset.partition_artifact)
    a = partition.groups["holdout_a"]
    b = partition.groups["holdout_b"]
    assert {case.scenario_family for case in a}.isdisjoint(case.scenario_family for case in b)
    assert {case.normalized_template_sha256 for case in a}.isdisjoint(
        case.normalized_template_sha256 for case in b
    )
    assert {case.semantic_structure_sha256 for case in a}.isdisjoint(
        case.semantic_structure_sha256 for case in b
    )


def test_dataset은_kind와_transition을_균형화하고_경계맥락을_포함한다() -> None:
    structure = yaml.safe_load((_CANDIDATE / "dataset-structure.yaml").read_text(encoding="utf-8"))
    assert (
        max(structure["primary_kind_counts"].values())
        - min(structure["primary_kind_counts"].values())
        <= 1
    )
    assert (
        max(structure["primary_operation_counts"].values())
        - min(structure["primary_operation_counts"].values())
        <= 1
    )
    assert set(structure["primary_operation_counts"]) == {
        "CREATE",
        "UPDATE",
        "RETRACT",
        "REAFFIRM",
        "RESOLVE",
    }
    assert structure["multi_batch_cases"] >= 100
    assert structure["long_context_cases"] >= 20
    assert structure["speakerless_turn_cases"] >= 20


def test_generator의_structure_signature와_slot_normalization은_a_b에서_겹치지_않는다() -> None:
    generated = []
    for number in range(1, 227):
        session, _, metadata = _case(number)
        generated.append((number, metadata["scenario_family"], _normalized_template(session)))
    a = generated[4:115]
    b = generated[115:226]
    assert len({family for _, family, _ in generated}) == 226
    assert len({template for _, _, template in generated}) == 226
    assert {family for _, family, _ in a}.isdisjoint(family for _, family, _ in b)
    assert {template for _, _, template in a}.isdisjoint(template for _, _, template in b)
    assert all(not re.search(r"\d|결제|배송|가람|나래", str(family)) for _, family, _ in generated)


def test_update는_교체와_조건추가의_문장과_citation을_구분한다() -> None:
    index = [
        json.loads(line)
        for line in (DATASETS / "index/synthetic-live-power-226/session.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    updates = [row for row in index if row["primary_operation"] == "UPDATE"]
    assert {row["semantic_operation"] for row in updates} == {"AMEND", "CORRECT"}
    for row in updates:
        case_id = row["session_id"]
        session = json.loads(
            (DATASETS / f"samples/synthetic-live-power-226/{case_id}.json").read_text(
                encoding="utf-8"
            )
        )
        expectation = json.loads(
            (DATASETS / f"samples/synthetic-live-power-226/expect/{case_id}.json").read_text(
                encoding="utf-8"
            )
        )
        event = expectation["events"][-1]
        roles = {citation["role"] for citation in event["citations"]}
        final_text = session["utterances"][-1]["text"]
        if row["semantic_operation"] == "AMEND":
            assert event["operation"] == "AMEND" and "CONDITIONS" in roles
            assert "조건을 추가" in final_text and "기존 내용은 유지" in final_text
        else:
            assert event["operation"] == "CORRECT" and "REFUTES" in roles
            assert "새 값으로 교체" in final_text


def test_dataset_본문에_식별자_조사오류가_없다() -> None:
    folder = DATASETS / "samples" / "synthetic-live-power-226"
    for path in folder.glob("syn-power-*.json"):
        text = path.read_text(encoding="utf-8")
        assert re.search(r"(?:프로젝트|담당자)-\d+(?:를|가)\b", text) is None


def test_partition의_family_overlap은_schema가_거절한다(tmp_path: Path) -> None:
    raw = yaml.safe_load((_CANDIDATE / "dataset-partition.yaml").read_text(encoding="utf-8"))
    raw["groups"]["holdout_b"][0]["scenario_family"] = raw["groups"]["holdout_a"][0][
        "scenario_family"
    ]
    path = tmp_path / "partition.yaml"
    path.write_text(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8")
    with pytest.raises(ValueError, match="scenario_family"):
        load_partition(path)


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


@pytest.mark.parametrize(
    "relative",
    [
        "src/heymoa/infrastructure/agent/live/graph.py",
        "src/heymoa/application/services/live/derive_changes.py",
        "benchmarks/grading/models/judge.py",
        "benchmarks/grading/claims/prompts/decomposition.md",
        "benchmarks/grading/claims/prompts/label.md",
        "uv.lock",
    ],
)
def test_실행_dependency나_lockfile_변조는_source_manifest가_막는다(
    tmp_path: Path, relative: str
) -> None:
    workspace = _workspace(tmp_path)
    _approve(workspace)
    path = workspace.repo / relative
    path.write_text(path.read_text(encoding="utf-8") + "\n변조", encoding="utf-8")
    problems = _candidate_problems(_experiment(), workspace)
    assert any(f"source manifest hash가 다릅니다: {relative}" in problem for problem in problems)


def test_source_closure는_실행_경계를_빠짐없이_찾는다() -> None:
    """동결 manifest 가 아니라 탐색 장치를 봅니다. 동결 기록은 코드가 바뀌면 어긋나는 것이 정상입니다."""
    declared = set(discover_source_closure(ROOT))
    assert {
        "benchmarks/index.py",
        "benchmarks/grading/execution/context.py",
        "benchmarks/grading/seats.py",
        "src/heymoa/application/dto/live/snapshot.py",
        "src/heymoa/infrastructure/server/live_client.py",
        "src/heymoa/infrastructure/server/schemas/live.py",
        "src/heymoa/infrastructure/persistence/search/proposal_index.py",
    } <= declared


def test_expectation_한글자_변조는_gate와_fingerprint가_막는다(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _approve(workspace)
    datasets = tmp_path / "datasets"
    shutil.copytree(DATASETS / "cards", datasets / "cards")
    shutil.copytree(DATASETS / "index", datasets / "index")
    shutil.copytree(
        DATASETS / "samples" / "synthetic-live-power-226",
        datasets / "samples" / "synthetic-live-power-226",
    )
    expectation = (
        datasets / "samples" / "synthetic-live-power-226" / "expect" / "syn-power-001.json"
    )
    expectation.write_text(
        expectation.read_text(encoding="utf-8").replace("주변 안건", "인접 안건", 1),
        encoding="utf-8",
    )
    changed_workspace = replace(workspace, datasets=datasets)
    failures = _candidate_problems(_experiment(), changed_workspace)
    assert any("expectation 정답·forbid" in problem for problem in failures)
    index = datasets / "index" / "synthetic-live-power-226" / "session.jsonl"
    rows = [json.loads(line) for line in index.read_text(encoding="utf-8").splitlines()]
    rows[0]["expectation_sha256"] = hashlib.sha256(expectation.read_bytes()).hexdigest()
    index.write_text(
        "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )
    failures = _candidate_problems(_experiment(), changed_workspace)
    assert any("dataset fingerprint" in problem for problem in failures)


def test_생성_dataset은_226개_본문과_기대값을_가진다() -> None:
    folder = DATASETS / "samples" / "synthetic-live-power-226"
    sessions = load_sessions(load_card("synthetic-live-power-226", root=DATASETS), root=DATASETS)
    expectations = load_expectations(folder / "expect")
    assert len(sessions.sessions) == 226
    assert set(expectations) == {session.session_id for session in sessions.sessions}


@pytest.mark.parametrize(
    ("context", "required"),
    [
        ("numeric-boundary", ("아니라", "이상", "%")),
        ("omitted-subject", ("외부 확인이 늦어지면",)),
        ("late-correction", ("고치겠습니다", "정정은 보류")),
    ],
)
def test_합성_context는_설명문이_아닌_실제_의미구조를_가진다(
    context: str, required: tuple[str, ...]
) -> None:
    found = []
    for number in range(1, 227):
        session, expectation, metadata = _case(number)
        if context not in expectation["coverage"]:
            continue
        text = "\n".join(str(line["text"]) for line in session["utterances"])
        assert all(value in text for value in required)
        assert len(str(metadata["semantic_structure_sha256"])) == 64
        events = expectation["events"]
        finals = expectation["final"]
        assert expectation["forbid"][0]["reject_unexpected"] is True
        if context == "numeric-boundary":
            boundary = [event for event in events if event["kind"] == "DECISION"]
            assert {event["operation"] for event in boundary} >= {"CREATE", "REAFFIRM"}
            assert any(event["must_not_mention"] for event in boundary)
            assert any(item["must_not_mention"] for item in finals if item["kind"] == "DECISION")
        elif context == "omitted-subject":
            assert any(
                line["speaker"] is None and "외부 확인이 늦어지면" in str(line["text"])
                for line in session["utterances"]
            )
            amendment = next(event for event in events if event["operation"] == "AMEND")
            assert "외부 확인이 늦어지면" in amendment["must_mention"]
            assert {citation["sequence"] for citation in amendment["citations"]} >= {3, 4}
        else:
            corrected = next(line for line in text.splitlines() if "고치겠습니다" in line)
            interim = re.search(r"10월 \d+일", corrected)
            assert interim is not None
            assert all(
                interim.group() in item["must_not_mention"]
                for item in finals
                if item["kind"] != "QUESTION"
            )
        found.append(str(session["session_id"]))
    assert found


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


def test_candidate_preflight는_현재_phase_expectation만_open한다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = _workspace(tmp_path)
    _approve(workspace)
    opened: list[Path] = []
    original = Path.open

    def open_spy(path: Path, *args: Any, **kwargs: Any) -> Any:
        if "synthetic-live-power-226" in path.parts and path.suffix == ".json":
            opened.append(path)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", open_spy)
    assert _candidate_problems(_experiment(), workspace) == ()
    expectations = {path.stem for path in opened if path.parent.name == "expect"}
    transcripts = {path.stem for path in opened if path.parent.name != "expect"}
    assert expectations == {"syn-power-001"}
    assert transcripts == set()


async def test_candidate_grading은_holdout_a밖의_본문과_expectation을_open하지_않는다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = _workspace(tmp_path)
    _approve(workspace)
    run, _ = _write_ungraded_candidate_run(workspace)
    opened: list[Path] = []
    original = Path.open

    def open_spy(path: Path, *args: Any, **kwargs: Any) -> Any:
        if "synthetic-live-power-226" in path.parts and path.suffix == ".json":
            opened.append(path)
        return original(path, *args, **kwargs)

    async def no_judge(*args: object, **kwargs: object) -> tuple[tuple[int, int], ClaimCounts]:
        return ((0, 0), ClaimCounts(0, 0))

    monkeypatch.setattr(Path, "open", open_spy)
    monkeypatch.setattr(grading_module, "_judge_folder", no_judge)
    (workspace.results / run / "judge-cassettes").mkdir()
    with pytest.raises(ValueError, match="cassette·meter 판정자 호출"):
        await grade_folder(
            workspace.results / run,
            workspace.datasets,
            settings=load_settings(DEFAULT_SETTINGS),
            budget=None,
            calls=ReplayedCalls(),
        )
    a = set(_holdout_case_ids(load_bundle(_CANDIDATE / "candidate-bundle.yaml")))
    b = set(_holdout_case_ids(load_bundle(_CANDIDATE / "candidate-bundle.yaml"), "b"))
    transcripts = {path.stem for path in opened if path.parent.name != "expect"}
    expectations = {path.stem for path in opened if path.parent.name == "expect"}
    assert transcripts == a
    assert expectations == a
    assert (transcripts | expectations).isdisjoint(b)


@pytest.mark.parametrize(
    "changed",
    ["expectation", "judge", "claim_judge", "context_lines", "scale", "transcript", "rubric"],
)
async def test_candidate_grading은_실행뒤_binding_toctou를_거절한다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, changed: str
) -> None:
    workspace = _workspace(tmp_path)
    run, _ = _write_ungraded_candidate_run(workspace)
    settings = load_settings(DEFAULT_SETTINGS)
    if changed == "expectation":
        datasets = tmp_path / "datasets"
        shutil.copytree(DATASETS, datasets)
        path = datasets / "samples/synthetic-live-power-226/expect/syn-power-005.json"
        path.write_text("{}\n", encoding="utf-8")
        workspace = replace(workspace, datasets=datasets)
    elif changed == "judge":
        settings = settings.model_copy(
            update={"judge": settings.judge.model_copy(update={"timeout_seconds": 121.0})}
        )
    elif changed == "claim_judge":
        settings = settings.model_copy(
            update={
                "claim_judge": settings.claim_judge.model_copy(update={"timeout_seconds": 121.0})
            }
        )
    elif changed == "context_lines":
        settings = settings.model_copy(
            update={"grading": settings.grading.model_copy(update={"live_context_lines": 0})}
        )
    elif changed == "scale":
        rubrics = tmp_path / "rubrics"
        shutil.copytree(ROOT / "benchmarks/grading/rubrics", rubrics)
        scale = rubrics / "scale.yaml"
        scale.write_text(scale.read_text(encoding="utf-8") + "\n# 변조\n", encoding="utf-8")
        monkeypatch.setattr(grading_module, "RUBRICS", rubrics)
    elif changed == "transcript":
        datasets = tmp_path / "datasets"
        shutil.copytree(DATASETS, datasets)
        path = datasets / "samples/synthetic-live-power-226/syn-power-005.json"
        path.write_text(
            path.read_text(encoding="utf-8").replace("확인", "재확인", 1), encoding="utf-8"
        )
        workspace = replace(workspace, datasets=datasets)
    else:
        manifest = workspace.results / run / "manifest.json"
        raw = json.loads(manifest.read_text(encoding="utf-8"))
        raw["candidate_binding"]["rubric_sha256"] = "e" * 64
        manifest.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(
        ValueError,
        match="expectation SHA|judge model|claim judge|context 설정|scale bytes|transcript bytes|rubric bytes",
    ):
        await grade_folder(
            workspace.results / run,
            workspace.datasets,
            settings=settings,
            budget=None,
            calls=ReplayedCalls(),
        )


async def test_holdout_expectation_손상은_예약전_preflight에서_blocked로_남는다(
    tmp_path: Path,
) -> None:
    workspace = _workspace(tmp_path)
    _approve(workspace)
    datasets = tmp_path / "datasets"
    shutil.copytree(DATASETS / "cards", datasets / "cards")
    shutil.copytree(DATASETS / "index", datasets / "index")
    shutil.copytree(
        DATASETS / "samples" / "synthetic-live-power-226",
        datasets / "samples" / "synthetic-live-power-226",
    )
    expectation = (
        datasets / "samples" / "synthetic-live-power-226" / "expect" / "syn-power-005.json"
    )
    expectation.write_text("{깨진 holdout expectation", encoding="utf-8")
    bundle = load_bundle(workspace.definitions / "app-600" / "candidate-bundle.yaml")
    assert workspace.execution_ledger is not None
    ledger = ExecutionLedger(workspace.execution_ledger)
    ledger.append(
        ExecutionEntry(
            candidate_bundle=bundle.candidate_bundle,
            bundle_hash=bundle_hash(bundle),
            experiment="app-600",
            lane="live.s1",
            phase="smoke_4",
            holdout="none",
            status="finished",
        )
    )
    changed_workspace = replace(workspace, datasets=datasets)
    await _write_baseline(changed_workspace)
    with pytest.raises(NotReadyError, match="expectation 정답·forbid"):
        await run_experiment(
            _holdout_experiment(workspace, "a"),
            changed_workspace,
            on=date(2026, 9, 15),
            settings=load_settings(DEFAULT_SETTINGS),
        )
    statuses = [
        entry.status
        for entry in ledger.entries(bundle.candidate_bundle, bundle_hash(bundle))
        if entry.phase == "holdout_a"
    ]
    assert statuses == ["blocked"]


async def test_holdout_a는_1건_baseline을_예약전에_blocked로_남긴다(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _approve(workspace)
    await _write_baseline(workspace)
    bundle = load_bundle(workspace.definitions / "app-600" / "candidate-bundle.yaml")
    baseline = workspace.results / bundle.evaluation.baseline.run / "records.jsonl"
    baseline.write_text(
        baseline.read_text(encoding="utf-8").splitlines()[0] + "\n", encoding="utf-8"
    )
    assert workspace.execution_ledger is not None
    ledger = ExecutionLedger(workspace.execution_ledger)
    ledger.append(
        ExecutionEntry(
            candidate_bundle=bundle.candidate_bundle,
            bundle_hash=bundle_hash(bundle),
            experiment="app-600",
            lane="live.s1",
            phase="smoke_4",
            holdout="none",
            status="finished",
        )
    )
    with pytest.raises(NotReadyError, match="111개 case"):
        await run_experiment(
            _holdout_experiment(workspace, "a"),
            workspace,
            on=date(2026, 9, 15),
            settings=load_settings(DEFAULT_SETTINGS),
        )
    statuses = [
        entry.status
        for entry in ledger.entries(bundle.candidate_bundle, bundle_hash(bundle))
        if entry.phase == "holdout_a"
    ]
    assert statuses == ["blocked"]


async def test_holdout_expectation은_예약뒤_runner에서_toctou를_다시_막는다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = _workspace(tmp_path)
    _approve(workspace)
    datasets = tmp_path / "datasets"
    shutil.copytree(DATASETS / "cards", datasets / "cards")
    shutil.copytree(DATASETS / "index", datasets / "index")
    shutil.copytree(
        DATASETS / "samples" / "synthetic-live-power-226",
        datasets / "samples" / "synthetic-live-power-226",
    )
    workspace = replace(workspace, datasets=datasets)
    bundle = load_bundle(workspace.definitions / "app-600" / "candidate-bundle.yaml")
    assert workspace.execution_ledger is not None
    ledger = ExecutionLedger(workspace.execution_ledger)
    ledger.append(
        ExecutionEntry(
            candidate_bundle=bundle.candidate_bundle,
            bundle_hash=bundle_hash(bundle),
            experiment="app-600",
            lane="live.s1",
            phase="smoke_4",
            holdout="none",
            status="finished",
        )
    )
    await _write_baseline(workspace)
    reserve = reserve_candidate_holdout

    def reserve_then_mutate(experiment: Experiment, candidate_workspace: Workspace) -> bool:
        reserved = reserve(experiment, candidate_workspace)
        expectation = (
            datasets / "samples" / "synthetic-live-power-226" / "expect" / "syn-power-005.json"
        )
        expectation.write_text("{예약 뒤 변조", encoding="utf-8")
        return reserved

    monkeypatch.setattr(runner_module, "reserve_candidate_holdout", reserve_then_mutate)
    with pytest.raises(NotReadyError, match="expectation 정답·forbid"):
        await run_experiment(
            _holdout_experiment(workspace, "a"),
            workspace,
            on=date(2026, 9, 15),
            settings=load_settings(DEFAULT_SETTINGS),
        )
    statuses = [
        entry.status
        for entry in ledger.entries(bundle.candidate_bundle, bundle_hash(bundle))
        if entry.phase == "holdout_a"
    ]
    assert statuses == ["reserved", "failed"]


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
    policies = apply_overrides(
        load_policies(),
        {
            "live.context.output_format": "candidate",
            "live.context.prompt": "live/candidate",
        },
    )
    assert schema == output_schema_of(policies)


def test_candidate_output_format은_candidate_schema를_binding한다() -> None:
    policies = apply_overrides(load_policies(), {"live.context.output_format": "candidate"})

    schema = output_schema_of(policies)["schema"]

    assert isinstance(schema, dict)
    assert tuple(schema["properties"]) == ("clusters", "drafts", "transitions")


def test_runtime_binding은_condition_override의_candidate_schema를_binding한다() -> None:
    experiment = load_experiment(_CANDIDATE / "smoke-1-definition.yaml")
    binding = runtime_binding_of(
        experiment,
        _CANDIDATE,
        load_policies(),
        load_settings(DEFAULT_SETTINGS),
    )
    policies = apply_overrides(
        load_policies(),
        {
            "live.context.output_format": "candidate",
            "live.context.prompt": "live/candidate",
        },
    )

    canonical = json.dumps(
        output_schema_of(policies), ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    assert binding.output_schema_sha256 == hashlib.sha256(canonical.encode()).hexdigest()
