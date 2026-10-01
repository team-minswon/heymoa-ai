"""실험 하나를 끝까지 돌립니다.

**케이스가 터져도 실험은 계속합니다.** 하나가 실패했다고 멈추면 나머지가 어땠는지 모른 채
다시 돌려야 하고, 그때 앞의 성공까지 다시 삽니다. 실패는 기록에 한 줄로 남고 실행 기록이
그것을 셉니다. **예외는 계측이 요청을 막았을 때입니다** — 그 뒤 케이스는 전부 같은 이유로
막히므로 거기서 멈추고 이유를 남깁니다.

**카세트는 실험끼리 나눠 씁니다.** 키가 요청의 본문이라 같은 프롬프트에 같은 입력이면 실험이
달라도 같은 키입니다. 실험마다 갈라 담으면 실험을 새로 만들 때마다 기준선을 다시 사고, 열 번
돌리면 열 번 냅니다. 조건이 프롬프트나 모델을 바꿔야 새 키가 되고, 그때 사는 것이 실제로
새로 재는 값입니다.

**조건마다 덮어쓰기를 적용한 정책으로 돕니다.** 실행 기록의 `conditions` 는 무엇을 덮어쓰라고
했는지이고 `policy_hashes`·`prompt_hashes` 는 조건마다 실제로 주입한 정책과 프롬프트입니다.
요청과 주입이 따로 있어야 둘이 어긋났을 때 기록이 그것을 말합니다.
"""

from contextlib import aclosing
from dataclasses import dataclass, replace
from datetime import date
from typing import Any

import httpx

from benchmarks.budget.meter import Budget, Meter
from benchmarks.cassette.registry import CassetteRegistry
from benchmarks.cassette.store import FileCassette, Mode
from benchmarks.cassette.transport import Gateway, Touched, build_cassette_transport
from benchmarks.chat.runtime.indexed_search import IndexShape, index_fingerprint, search_label
from benchmarks.chat.runtime.search import SEARCH_DOUBLE
from benchmarks.correspondence import correspondence_of
from benchmarks.datasets.card import DatasetCard, load_card
from benchmarks.datasets.fingerprint import (
    body_check,
    content_sha_of,
    dataset_fingerprint,
    load_index_rows,
    sample_split,
)
from benchmarks.experiment.adapters import ADAPTERS, CASE_LOADERS, CASE_SELECTORS
from benchmarks.experiment.candidate_binding import candidate_run_binding
from benchmarks.experiment.candidate_gate import case_ids_of, load_candidate
from benchmarks.experiment.candidate_lanes import adapter_for as candidate_adapter_for
from benchmarks.experiment.definition import Experiment, Workflow
from benchmarks.experiment.execution_ledger import AlreadyConsumedError, ExecutionStatus
from benchmarks.experiment.manifest import (
    ExperimentRecord,
    call_site_settings,
    code_revision,
    now,
    policy_hash,
    prompt_hashes,
    prompt_sources,
    served_of,
    usage_of,
)
from benchmarks.experiment.overrides import apply_overrides, with_prompt_files
from benchmarks.experiment.preflight import (
    NotReadyError,
    Workspace,
    record_candidate_execution,
    require_ready,
    reserve_candidate_holdout,
)
from benchmarks.experiment.recording import ExperimentFolder, folder_name, next_sequence
from benchmarks.experiment.workflows.port import CaseSet, RunContext, SearchIndex, WorkflowAdapter
from benchmarks.report.comparison.alignment import require_comparable
from benchmarks.report.comparison.baseline import fetch_baseline
from benchmarks.settings import BenchmarkSettings
from benchmarks.storage.archive import ResultArchive
from heymoa.infrastructure.config.settings import LlmSettings
from heymoa.infrastructure.policies.loading import Policies, load_policies

__all__ = ["Outcome", "run_experiment"]


@dataclass(frozen=True, slots=True)
class Outcome:
    """실험 하나의 결과입니다."""

    record: ExperimentRecord
    directory: ExperimentFolder


async def run_experiment(
    experiment: Experiment,
    workspace: Workspace,
    *,
    on: date,
    settings: BenchmarkSettings,
    policies: Policies | None = None,
    gateway: Gateway = httpx.AsyncHTTPTransport,
    archive: ResultArchive | None = None,
) -> Outcome:
    """정의 하나를 조건마다 돌리고 기록을 남깁니다.

    Args:
        archive: 정의가 가리킨 기준선 결과가 로컬에 없을 때 받을 결과 버킷입니다.

    Raises:
        NotReadyError: 띄우기 전 검사에 걸렸습니다.
        ReportError: 가리킨 기준선 결과를 찾지 못했거나 이 실험과 나란히 놓을 수 없습니다.
        StorageError: 기준선 결과를 버킷에서 받지 못했습니다.
    """
    # 결과 폴더를 연 뒤의 모든 상태를 같은 try/finally 범위에 두어 취소돼도 manifest를 닫습니다.
    policy = policies or load_policies()
    try:
        require_ready(
            experiment,
            workspace,
            policy,
            settings,
            minimum_samples=settings.experiment.minimum_samples,
        )
    except NotReadyError as error:
        record_candidate_execution(
            experiment,
            workspace,
            ExecutionStatus.BLOCKED,
            reason="; ".join(error.problems),
        )
        raise
    except BaseException as error:
        if experiment.candidate_bundle is not None:
            record_candidate_execution(
                experiment,
                workspace,
                ExecutionStatus.BLOCKED,
                reason=f"preflight {type(error).__name__}: {error}",
            )
        raise
    try:
        reserve_candidate_holdout(experiment, workspace)
        budget = _budget_of(experiment, workspace)
        adapter = (
            candidate_adapter_for(experiment.experimental_lane or "", experiment.workflow)
            if experiment.candidate_bundle is not None
            else ADAPTERS[experiment.workflow]
        )
        card = load_card(experiment.dataset, root=workspace.datasets)
        index = load_index_rows(card, root=workspace.datasets)
        loaded = _load_cases(experiment, workspace, card, index)
        fingerprint = dataset_fingerprint(card, index)
        _require_baseline(experiment, workspace, archive, fingerprint)
        case_ids = [case_id for case_id, _ in loaded.cases]
        sequence = next_sequence(workspace.results)
        directory = ExperimentFolder(workspace.results / folder_name(experiment, sequence, on))
        directory.open(experiment)
        recording, applied = _prepare_recording(
            experiment,
            workspace,
            policy,
            budget,
            loaded,
            index,
            fingerprint,
            case_ids,
            settings,
            sequence,
            directory,
        )
    except AlreadyConsumedError:
        # 예약 원장이 같은 잠금 구간에서 BLOCKED를 먼저 남겼습니다.
        raise
    except BaseException as error:
        if experiment.candidate_bundle is not None:
            record_candidate_execution(
                experiment,
                workspace,
                ExecutionStatus.FAILED,
                reason=f"{type(error).__name__}: {error}",
            )
        raise

    record_candidate_execution(
        experiment, workspace, ExecutionStatus.STARTED, run=directory.folder.name
    )
    try:
        for condition in experiment.conditions:
            if recording.meter.refusal is not None:
                break
            await _run_condition(
                experiment.mode,
                _Condition(experiment.name, condition.name, applied[condition.name]),
                _Workload(
                    adapter,
                    loaded,
                    settings,
                    workspace.index_database if experiment.needs_index else "",
                ),
                recording,
                gateway,
            )
    finally:
        # 취소로 빠져나가도 어디까지 갔는지는 남깁니다. 안 남기면 돌다 만 실험과 안 돈
        # 실험이 파일에서 똑같아 보입니다.
        try:
            _close_record(recording, budget)
            recording.record.write(directory.folder)
        except BaseException as error:
            record_candidate_execution(
                experiment,
                workspace,
                ExecutionStatus.FAILED,
                reason=f"실행 기록 마감 {type(error).__name__}: {error}",
                run=directory.folder.name,
            )
            raise
        status = ExecutionStatus.FINISHED if recording.record.ok else ExecutionStatus.FAILED
        record_candidate_execution(
            experiment,
            workspace,
            status,
            reason=recording.record.stopped_by
            or ("실행 결과가 완결되지 않았습니다" if not recording.record.ok else ""),
            run=directory.folder.name,
        )
    return Outcome(recording.record, directory)


def _load_cases(
    experiment: Experiment,
    workspace: Workspace,
    card: DatasetCard,
    index: dict[str, dict[str, Any]],
) -> CaseSet[Any]:
    """Candidate는 동결한 phase만 읽고 그 본문을 색인과 즉시 대조합니다."""
    if experiment.candidate_bundle is None:
        return _limit_cases(
            CASE_LOADERS[experiment.workflow](experiment.dataset, workspace.datasets),
            experiment.max_cases,
        )
    selected = case_ids_of(experiment, workspace.definitions)
    expected_content = {
        case_id: str(index.get(case_id, {}).get("content_sha", "")) for case_id in selected
    }
    loaded = CASE_SELECTORS[experiment.workflow](
        experiment.dataset, workspace.datasets, selected, expected_content
    )
    folder = workspace.datasets / "samples" / experiment.dataset
    expectation_folder = folder / "expect"
    stale_expectations = [
        case_id
        for case_id in selected
        if not (path := expectation_folder / f"{case_id}.json").is_file()
        or index.get(case_id, {}).get("expectation_sha256") != content_sha_of(path)
    ]
    if stale_expectations:
        raise NotReadyError(
            (
                "선택한 candidate expectation 정답·forbid가 동결 색인과 다릅니다: "
                f"{', '.join(stale_expectations)}",
            )
        )
    if tuple(case_id for case_id, _ in loaded.cases) != selected:
        raise NotReadyError(("candidate loader가 동결된 case 순서를 적용하지 않았습니다",))
    return loaded


def _require_baseline(
    experiment: Experiment, workspace: Workspace, archive: ResultArchive | None, fingerprint: str
) -> None:
    """가리킨 기준선 결과를 결과 폴더를 열기 전에 확보하고 맞춰 봅니다. 돈을 쓴 뒤에 비교를 거절당하지 않게 합니다."""
    if experiment.baseline is None:
        return
    baseline = ExperimentRecord.read(
        fetch_baseline(experiment.baseline, workspace.results, archive)
    )
    require_comparable(
        baseline,
        workflow=experiment.baseline.lane.value,
        mode=experiment.mode.value,
        dataset_fingerprint=fingerprint,
    )


def _budget_of(experiment: Experiment, workspace: Workspace) -> Budget | None:
    """과금되는 실행의 조건입니다. 재생은 과금되지 않습니다.

    Raises:
        NotReadyError: 게이트웨이로 나가는데 승인이나 상한이 없습니다.
    """
    if experiment.mode is Mode.REPLAY:
        return None
    if workspace.paid is None or experiment.max_usd is None:
        raise NotReadyError(("유료 실행의 승인이나 상한이 없습니다",))
    return workspace.paid.to_budget(experiment.max_usd)


def _limit_cases[T](loaded: CaseSet[T], max_cases: int | None) -> CaseSet[T]:
    """앞에서부터 상한만큼만 남깁니다. 표본을 늘려 가며 비용과 시간을 볼 때 씁니다."""
    return loaded if max_cases is None else replace(loaded, cases=loaded.cases[:max_cases])


@dataclass(frozen=True, slots=True)
class _Workload:
    """무엇을 어떻게 돌리나입니다. 자리의 adapter 와 읽어 둔 케이스와 조정 값입니다."""

    adapter: WorkflowAdapter[Any]
    loaded: CaseSet[Any]
    settings: BenchmarkSettings
    index_database: str
    """비면 검색은 대역입니다."""


@dataclass(frozen=True, slots=True)
class _Recording:
    """조건 하나를 도는 동안 쓰고 세는 자리들입니다. 실험 하나가 끝날 때까지 같은 것을 씁니다."""

    cassette: FileCassette
    touched: Touched
    meter: Meter
    directory: ExperimentFolder
    record: ExperimentRecord


@dataclass(frozen=True, slots=True)
class _Condition:
    """조건 하나입니다. 모델은 조건마다 새 클라이언트로 만들어 여기 없습니다."""

    experiment: str
    name: str
    policies: Policies


def _prepare_recording(
    experiment: Experiment,
    workspace: Workspace,
    policy: Policies,
    budget: Budget | None,
    loaded: CaseSet[Any],
    index: dict[str, dict[str, Any]],
    fingerprint: str,
    case_ids: list[str],
    settings: BenchmarkSettings,
    sequence: int,
    directory: ExperimentFolder,
) -> tuple[_Recording, dict[str, Policies]]:
    """예약 뒤 prompt·manifest·meter 준비까지 한 실패 기록 경계 안에서 끝냅니다."""
    revision, dirty = code_revision(workspace.repo)
    declared = {
        condition.name: with_prompt_files(condition, workspace.definitions)
        for condition in experiment.conditions
    }
    applied = {name: apply_overrides(policy, each) for name, each in declared.items()}
    candidate_binding = _candidate_binding(experiment, workspace, policy, settings, index)
    record = ExperimentRecord(
        run=experiment.name,
        sequence=sequence,
        kind=experiment.kind.value,
        workflow=experiment.workflow.value,
        variable=experiment.variable.value,
        dataset=experiment.dataset,
        mode=experiment.mode.value,
        expected=len(experiment.conditions) * len(loaded.cases),
        code_rev=revision,
        code_dirty=dirty,
        dataset_origin=loaded.origin,
        dataset_fingerprint=fingerprint,
        dataset_body_check=body_check(loaded.origin, index).value,
        case_content_shas={
            case_id: index.get(case_id, {}).get("content_sha") for case_id in case_ids
        },
        sample_split=sample_split(index, case_ids),
        candidate_binding=candidate_binding,
        runtime_binding_sha256=str(candidate_binding.get("runtime_binding_sha256", "")),
        prompt_hash=prompt_hashes(policy.prompt_fallbacks),
        policy_hash=policy_hash(policy),
        conditions={
            condition.name: dict(condition.overrides) for condition in experiment.conditions
        },
        policy_hashes={name: policy_hash(each) for name, each in applied.items()},
        prompt_hashes={
            name: prompt_hashes(each.prompt_fallbacks) for name, each in applied.items()
        },
        prompt_sources={
            condition.name: prompt_sources(condition, applied[condition.name].prompt_fallbacks)
            for condition in experiment.conditions
        },
        call_sites={name: call_site_settings(each) for name, each in applied.items()},
        search_double=_search_double(experiment),
        search_index=_search_index(experiment, loaded, applied, settings),
        correspondence=correspondence_of(declared, applied, load_policies()),
        started_at=now(),
    )
    recording = _Recording(
        FileCassette(workspace.cassettes),
        Touched(),
        Meter(experiment.name, sequence, budget),
        directory,
        record,
    )
    return recording, applied


def _search_double(experiment: Experiment) -> str:
    if experiment.workflow is not Workflow.CHAT:
        return ""
    return search_label() if experiment.needs_index else SEARCH_DOUBLE


def _search_index(
    experiment: Experiment,
    loaded: CaseSet[Any],
    applied: dict[str, Policies],
    settings: BenchmarkSettings,
) -> dict[str, dict[str, str]]:
    """조건마다 색인의 임베딩 모델과 지문입니다. 조건이 자르기 크기나 모델을 바꾸면 지문이 갈립니다."""
    if not experiment.needs_index:
        return {}
    cases = [case for _, case in loaded.cases]
    shapes = {
        name: IndexShape.of(each, settings.chat.note_line_interval_ms)
        for name, each in applied.items()
    }
    return {
        name: {
            "embedding_model": shape.embedding_model,
            "fingerprint": index_fingerprint(cases, shape),
        }
        for name, shape in shapes.items()
    }


def _candidate_binding(
    experiment: Experiment,
    workspace: Workspace,
    policies: Policies,
    settings: BenchmarkSettings,
    index: dict[str, dict[str, Any]],
) -> dict[str, object]:
    if experiment.candidate_bundle is None:
        return {}
    path, bundle = load_candidate(experiment, workspace.definitions)
    from benchmarks.experiment.candidate_binding import runtime_binding_of

    runtime = runtime_binding_of(experiment, workspace.definitions, policies, settings)
    return candidate_run_binding(
        experiment,
        bundle,
        path.parent,
        settings,
        {case_id: row.get("content_sha") for case_id, row in index.items()},
        runtime.sha256,
    )


def _close_record(recording: _Recording, budget: Budget | None) -> None:
    """실행이 어떻게 끝났든 기록을 닫습니다."""
    record, meter = recording.record, recording.meter
    # 카세트가 공유라 "무엇이 들었나" 는 이 실험을 안 가립니다. 이 실험이 본 것을 남깁니다.
    record.cassette_hash = recording.touched.digest()
    record.cassette_keys = sorted(recording.touched.keys - recording.touched.misses)
    record.cassette_misses = len(recording.touched.misses)
    record.served = served_of(recording.touched)
    record.usage = usage_of(meter)
    if budget is not None:
        record.pricing_hash = budget.pricing.fingerprint
        record.cap_usd = str(budget.cap_usd)
        record.overspent_usd = str(meter.overspent_usd)
    record.aborted = record.expected - record.actual - record.failed
    if meter.refusal is not None:
        record.stopped_by = meter.refusal
    if record.aborted and not record.stopped_by:
        record.stopped_by = "실행이 끝나기 전에 멈췄습니다"
    record.finished_at = now()


async def _run_condition(
    mode: Mode, condition: _Condition, workload: _Workload, recording: _Recording, gateway: Gateway
) -> None:
    settings = LlmSettings()
    policy = condition.policies
    inner = None if mode is Mode.REPLAY else gateway()
    transport = build_cassette_transport(
        mode, recording.cassette, inner, recording.touched, meter=recording.meter
    )
    async with httpx.AsyncClient(
        transport=transport, timeout=policy.gateway.request_timeout_seconds
    ) as client:
        models = CassetteRegistry(
            settings.api_key.get_secret_value() or "benchmark",
            settings.base_url,
            timeout_seconds=policy.gateway.request_timeout_seconds,
            providers=policy.gateway.allowed_providers,
            client=client,
        )
        index = (
            SearchIndex(workload.index_database, models.embeddings(policy.gateway.embedding))
            if workload.index_database
            else None
        )
        run = RunContext(
            condition.experiment, condition.name, policy, models, workload.settings, index
        )
        async with aclosing(workload.adapter.rows(workload.loaded, run)) as rows:
            async for row in rows:
                recording.directory.append(row)
                if row["ok"]:
                    recording.record.actual += 1
                else:
                    recording.record.failed += 1
                if recording.meter.refusal is not None:
                    return
