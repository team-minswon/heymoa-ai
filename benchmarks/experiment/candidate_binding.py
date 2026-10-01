"""Candidate bundle을 runner가 실제로 쓰는 값과 결속합니다."""

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import yaml

from benchmarks.cassette.store import Mode
from benchmarks.datasets.card import DataClass, Format, load_card
from benchmarks.datasets.fingerprint import dataset_fingerprint, load_index_rows
from benchmarks.experiment.adapters import CASE_SELECTORS
from benchmarks.experiment.candidate_bundle import (
    CandidateBundle,
    ConditionBinding,
    RuntimeBinding,
)
from benchmarks.experiment.candidate_lanes import identity_for
from benchmarks.experiment.candidate_partition import load_partition, phase_cases
from benchmarks.experiment.candidate_power import load_power_plan, power_problems
from benchmarks.experiment.candidate_sources import load_source_manifest, source_problems
from benchmarks.experiment.candidate_workflows import candidate_workflow_binding_for
from benchmarks.experiment.definition import Condition, Experiment, Workflow
from benchmarks.experiment.manifest import prompt_hashes
from benchmarks.experiment.overrides import apply_overrides, with_prompt_files
from benchmarks.grading.claims.model_io.rendering import lane_prompt_texts
from benchmarks.grading.claims.templates import ClaimPromptSnapshot
from benchmarks.grading.models.rubric import RUBRICS
from benchmarks.settings import BenchmarkSettings
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.infrastructure.agent.live.model_io.candidate_output import (
    build_candidate_output_schema,
)
from heymoa.infrastructure.agent.live.model_io.output import build_output_schema
from heymoa.infrastructure.policies.loading import Policies

__all__ = [
    "candidate_case_ids",
    "candidate_run_binding",
    "condition_binding_of",
    "output_schema_of",
    "problems_of",
    "runtime_binding_of",
]


def _sha(value: object) -> str:
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def runtime_binding_of(
    experiment: Experiment,
    definitions: Path,
    policies: Policies,
    settings: BenchmarkSettings,
) -> RuntimeBinding:
    """Runner가 적용할 condition·prompt·policy·model·schema의 실제 hash를 만듭니다."""
    workflow = candidate_workflow_binding_for(experiment.workflow)
    conditions = tuple(
        condition_binding_of(item, definitions, policies, experiment.workflow)
        for item in experiment.conditions
    )
    applied = tuple(
        apply_overrides(policies, with_prompt_files(item, definitions))
        for item in experiment.conditions
    )
    schema_hashes = {_sha(workflow.output_schema_of(item)) for item in applied}
    if len(schema_hashes) != 1:
        raise ValueError("candidate condition마다 output schema가 다릅니다")
    output_schema_sha256 = schema_hashes.pop()
    lane = experiment.experimental_lane or ""
    values = {
        "workflow": experiment.workflow.value,
        "experimental_lane": lane,
        "lane_implementation": identity_for(lane, experiment.workflow).model_dump(mode="json"),
        "benchmark_settings": workflow.settings_of(settings),
        "conditions": [item.model_dump(mode="json") for item in conditions],
        "output_schema_sha256": output_schema_sha256,
        "source_manifest": "source-manifest.yaml",
        "source_manifest_sha256": hashlib.sha256(
            (
                definitions
                / Path(experiment.candidate_bundle or "").parent
                / "source-manifest.yaml"
            ).read_bytes()
        ).hexdigest(),
    }
    return RuntimeBinding.model_validate(values | {"sha256": _sha(values)})


def condition_binding_of(
    condition: Condition,
    definitions: Path,
    policies: Policies,
    workflow: Workflow,
) -> ConditionBinding:
    """Prompt 파일을 compile한 뒤 workflow callback이 고른 실제 적용값을 hash합니다."""
    prompt_files = {
        name: hashlib.sha256((definitions / path).read_bytes()).hexdigest()
        for name, path in sorted(condition.prompts.items())
    }
    declaration = {
        "name": condition.name,
        "overrides": condition.overrides,
        "prompt_files": prompt_files,
    }
    applied = apply_overrides(policies, with_prompt_files(condition, definitions))
    callbacks = candidate_workflow_binding_for(workflow)
    prompt_names = callbacks.prompt_names_of(applied)
    return ConditionBinding(
        name=condition.name,
        declaration_sha256=_sha(declaration),
        policy_sha256=_sha(callbacks.policy_state_of(applied)),
        model_spec_sha256=_sha(callbacks.model_state_of(applied)),
        prompt_hashes={
            prompt_name: hashlib.sha256(applied.prompt_fallbacks[prompt_name].encode()).hexdigest()
            for prompt_name in prompt_names
        },
    )


def output_schema_of(policies: Policies) -> dict[str, object]:
    policy = ClassificationPolicy(max_window_lines=policies.live.max_context_segments)
    bounds = (
        policy.max_batch_lines,
        policy.max_shortlist_items,
        policy.max_deltas,
        policy.max_window_lines,
    )
    if policies.live.context.output_format == "candidate":
        return build_candidate_output_schema(*bounds, policy.max_candidate_codepoints)
    return build_output_schema(*bounds)


def candidate_case_ids(
    experiment: Experiment, bundle: CandidateBundle, bundle_root: Path
) -> tuple[str, ...]:
    """정의의 max_cases가 아니라 동결된 phase partition에서 실제 case를 고릅니다."""
    partition = load_partition(bundle_root / bundle.dataset.partition_artifact)
    return tuple(case.case_id for case in phase_cases(partition, experiment.phase))


def candidate_run_binding(
    experiment: Experiment,
    bundle: CandidateBundle,
    bundle_root: Path,
    settings: BenchmarkSettings,
    case_content_shas: dict[str, str | None],
    runtime_binding_sha256: str,
) -> dict[str, object]:
    """실행·채점이 다시 대조할 phase별 승인값을 manifest에 싣습니다."""
    selected = phase_cases(
        load_partition(bundle_root / bundle.dataset.partition_artifact), experiment.phase
    )
    evaluation = bundle.evaluation
    return {
        "workflow": experiment.workflow.value,
        "bundle_hash": _bundle_hash(bundle),
        "comparison_identity": evaluation.comparison_identity,
        "phase": experiment.phase.value if experiment.phase is not None else "",
        "runtime_binding_sha256": runtime_binding_sha256,
        "case_ids": [case.case_id for case in selected],
        "case_content_shas": {
            case.case_id: case_content_shas.get(case.case_id) for case in selected
        },
        "expectation_sha256": {case.case_id: case.expectation_sha256 for case in selected},
        "rubric": evaluation.rubric,
        "rubric_sha256": evaluation.rubric_sha256,
        "judge": evaluation.judge,
        "judge_settings_sha256": evaluation.judge_settings_sha256,
        "claim_judge": evaluation.claim_judge,
        "claim_judge_settings_sha256": evaluation.claim_judge_settings_sha256,
        "grading_settings_sha256": evaluation.grading_settings_sha256,
        "live_context_lines": evaluation.live_context_lines,
        "scale_sha256": evaluation.scale_sha256,
        "claim_prompt_hashes": evaluation.claim_prompt_hashes,
    }


def _bundle_hash(bundle: CandidateBundle) -> str:
    from benchmarks.experiment.candidate_bundle import bundle_hash

    return bundle_hash(bundle)


def problems_of(
    experiment: Experiment,
    bundle: CandidateBundle,
    definitions: Path,
    datasets: Path,
    policies: Policies,
    settings: BenchmarkSettings,
    bundle_root: Path,
    repo: Path,
) -> tuple[str, ...]:
    """동결 dataset과 실제 runner binding이 지금 실행값과 같은지 확인합니다."""
    problems = [*_dataset_problems(experiment, bundle, datasets, bundle_root)]
    if experiment.workflow not in CASE_SELECTORS:
        problems.append(
            f"candidate phase selector가 등록되지 않았습니다: {experiment.workflow.value}"
        )
    try:
        manifest = load_source_manifest(bundle_root / bundle.runtime_binding.source_manifest)
    except (OSError, ValueError, yaml.YAMLError) as error:
        problems.append(f"source manifest를 읽지 못했습니다: {error}")
    else:
        problems.extend(source_problems(manifest, repo))
    try:
        actual = runtime_binding_of(experiment, definitions, policies, settings)
    except (KeyError, OSError, ValueError) as error:
        problems.append(f"candidate runtime binding을 계산하지 못했습니다: {error}")
    else:
        expected_runtime = (
            bundle.evaluation.baseline.runtime_binding_sha256
            if experiment.kind.value == "baseline"
            else bundle.runtime_binding.sha256
        )
        if actual.sha256 != expected_runtime:
            problems.append("candidate runtime binding hash가 승인 binding과 다릅니다")
        if experiment.kind.value != "baseline":
            problems.extend(_runtime_problems(bundle.runtime_binding, actual))
    rubric = Path(__file__).parents[1] / "grading" / "rubrics" / f"{bundle.evaluation.rubric}.yaml"
    if (
        not rubric.is_file()
        or hashlib.sha256(rubric.read_bytes()).hexdigest() != bundle.evaluation.rubric_sha256
    ):
        problems.append("candidate grading rubric bytes가 승인 binding과 다릅니다")
    if (
        settings.judge.model != bundle.evaluation.judge
        or _sha(settings.judge.model_dump(mode="json")) != bundle.evaluation.judge_settings_sha256
    ):
        problems.append("candidate judge model·settings가 승인 binding과 다릅니다")
    if (
        settings.claim_judge.model != bundle.evaluation.claim_judge
        or _sha(settings.claim_judge.model_dump(mode="json"))
        != bundle.evaluation.claim_judge_settings_sha256
    ):
        problems.append("candidate claim judge model·settings가 승인 binding과 다릅니다")
    if (
        _sha(settings.grading.model_dump(mode="json")) != bundle.evaluation.grading_settings_sha256
        or settings.grading.live_context_lines != bundle.evaluation.live_context_lines
    ):
        problems.append("candidate grading context 설정이 승인 binding과 다릅니다")
    scale = RUBRICS / "scale.yaml"
    if (
        not scale.is_file()
        or hashlib.sha256(scale.read_bytes()).hexdigest() != bundle.evaluation.scale_sha256
    ):
        problems.append("candidate grading scale bytes가 승인 binding과 다릅니다")
    claim_prompts = lane_prompt_texts(ClaimPromptSnapshot.load(), bundle.runtime_binding.workflow)
    if prompt_hashes(claim_prompts) != bundle.evaluation.claim_prompt_hashes:
        problems.append("candidate claim prompt 문장이 승인 binding과 다릅니다")
    if (
        bundle.retrieval is not None
        and experiment.experimental_lane in bundle.retrieval.required_lanes
    ):
        problems.append("live retrieval lane을 실행할 실제 index-backed adapter와 증거가 없습니다")
    if experiment.kind.value == "baseline" and not _is_clean_descendant(
        repo, bundle.evaluation.baseline.base_code_rev
    ):
        problems.append(
            "paired baseline은 동결한 clean base revision의 descendant에서 실행해야 합니다"
        )
    return tuple(problems)


def _is_clean_descendant(repo: Path, base_rev: str) -> bool:
    git = shutil.which("git")
    if git is None:
        return False
    try:
        found = subprocess.run(  # noqa: S603
            [git, "-C", str(repo), "merge-base", "--is-ancestor", base_rev, "HEAD"],
            capture_output=True,
            check=False,
        )
        dirty = subprocess.run(  # noqa: S603
            [git, "-C", str(repo), "status", "--porcelain"],
            capture_output=True,
            check=True,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return found.returncode == 0 and not dirty


def _dataset_problems(
    experiment: Experiment, bundle: CandidateBundle, datasets: Path, bundle_root: Path
) -> list[str]:
    try:
        card = load_card(experiment.dataset, root=datasets)
        rows = load_index_rows(card, root=datasets)
        partition = load_partition(bundle_root / bundle.dataset.partition_artifact)
        power = load_power_plan(bundle_root / bundle.power.artifact)
    except (KeyError, OSError, ValueError) as error:
        return [f"candidate dataset metadata를 읽지 못했습니다: {error}"]
    expected = bundle.dataset
    problems = []
    if experiment.dataset != expected.name:
        problems.append(f"candidate bundle이 잠근 dataset이 아닙니다: {experiment.dataset}")
    if card.data_class is None and experiment.mode is not Mode.REPLAY:
        problems.append("data_class가 분류되지 않은 dataset은 외부 provider로 보내지 않습니다")
    elif card.data_class is DataClass.MEETING_BODY and experiment.mode is not Mode.REPLAY:
        problems.append("실제 회의 본문은 외부 provider로 보내지 않습니다")
    if card.data_class is not expected.data_class:
        problems.append("dataset card의 data_class가 candidate bundle과 다릅니다")
    if card.group_keys != expected.group_keys or partition.group_keys != expected.group_keys:
        problems.append("dataset card·partition의 source group key가 bundle과 다릅니다")
    if dataset_fingerprint(card, rows) != expected.fingerprint:
        problems.append("dataset fingerprint가 candidate bundle의 동결값과 다릅니다")
    if card.format is not Format.JSON:
        problems.append("candidate partition을 선택적으로 읽는 JSON adapter가 아닌 dataset입니다")
    problems.extend(power_problems(power, bundle.power))
    all_cases = tuple(case for group in partition.groups.values() for case in group)
    if len(rows) != len(all_cases) or set(rows) != {case.case_id for case in all_cases}:
        problems.append("dataset index와 동결 partition의 전체 case가 다릅니다")
    for case in all_cases:
        row = rows.get(case.case_id, {})
        if (
            row.get("source_project_id") != case.source_project_id
            or row.get("source_meeting_id") != case.source_meeting_id
            or row.get("scenario_family") != case.scenario_family
        ):
            problems.append(
                f"{case.case_id}의 source meeting/project group 또는 scenario family가 다릅니다"
            )
        if row.get("normalized_template_sha256") != case.normalized_template_sha256:
            problems.append(f"{case.case_id}의 normalized template가 다릅니다")
        if row.get("expectation_sha256") != case.expectation_sha256:
            problems.append(f"{case.case_id}의 expectation 정답·forbid가 동결값과 다릅니다")
    if len(partition.groups["holdout_a"]) != power.holdout_a_cases:
        problems.append("holdout A 표본 수가 power plan과 다릅니다")
    if len(partition.groups["holdout_b"]) != power.holdout_b_cases:
        problems.append("holdout B 표본 수가 power plan과 다릅니다")
    selected = tuple(case.case_id for case in phase_cases(partition, experiment.phase))
    selected_cases = {case.case_id: case for case in phase_cases(partition, experiment.phase)}
    expectation_root = datasets / "samples" / experiment.dataset / "expect"
    for case_id in selected:
        path = expectation_root / f"{case_id}.json"
        if (
            not path.is_file()
            or hashlib.sha256(path.read_bytes()).hexdigest()
            != selected_cases[case_id].expectation_sha256
        ):
            problems.append(f"{case_id}의 expectation 정답·forbid가 동결값과 다릅니다")
    if missing := sorted(set(selected) - rows.keys()):
        problems.append(f"candidate partition case가 index에 없습니다: {', '.join(missing)}")
    if experiment.max_cases != len(selected):
        phase = experiment.phase.value if experiment.phase is not None else "미지정 phase"
        problems.append(f"{phase}는 동결된 case {len(selected)}건을 써야 합니다")
    return problems


def _runtime_problems(expected: RuntimeBinding, actual: RuntimeBinding) -> list[str]:
    problems = []
    if actual.workflow != expected.workflow:
        problems.append(f"candidate workflow가 다릅니다: {actual.workflow} != {expected.workflow}")
    if actual.experimental_lane != expected.experimental_lane:
        problems.append("candidate experimental_lane이 승인 binding과 다릅니다")
    if actual.lane_implementation != expected.lane_implementation:
        problems.append("candidate lane의 adapter·dispatch 구현 정체성이 다릅니다")
    if actual.benchmark_settings != expected.benchmark_settings:
        problems.append("candidate workflow별 BenchmarkSettings 적용값이 다릅니다")
    if actual.conditions != expected.conditions:
        problems.append("candidate prompt·model·policy override binding이 runner 적용값과 다릅니다")
    if actual.output_schema_sha256 != expected.output_schema_sha256:
        problems.append("candidate output schema가 runner 적용 schema와 다릅니다")
    if (
        actual.source_manifest != expected.source_manifest
        or actual.source_manifest_sha256 != expected.source_manifest_sha256
    ):
        problems.append("candidate source dependency manifest가 승인 binding과 다릅니다")
    if actual.sha256 != expected.sha256:
        problems.append("candidate runtime binding hash가 runner 적용값과 다릅니다")
    return problems
