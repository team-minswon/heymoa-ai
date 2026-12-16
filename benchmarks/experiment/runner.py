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
from benchmarks.chat.runtime.search import SEARCH_DOUBLES
from benchmarks.correspondence import correspondence_of
from benchmarks.datasets.card import load_card
from benchmarks.datasets.fingerprint import (
    body_check,
    dataset_fingerprint,
    load_index_rows,
    sample_split,
)
from benchmarks.experiment.adapters import ADAPTERS, CASE_LOADERS
from benchmarks.experiment.definition import Experiment, Student, Workflow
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
from benchmarks.experiment.preflight import NotReadyError, Workspace, require_ready
from benchmarks.experiment.recording import ExperimentFolder, folder_name, next_sequence
from benchmarks.experiment.workflows.port import CaseSet, RunContext, SearchIndex, WorkflowAdapter
from benchmarks.languages import load_language_pack
from benchmarks.meeting_links.codex import CodexRegistry
from benchmarks.report.comparison.alignment import require_comparable
from benchmarks.report.comparison.baseline import fetch_baseline
from benchmarks.settings import BenchmarkSettings
from benchmarks.storage.archive import ResultArchive
from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.config.settings import LlmSettings
from heymoa.infrastructure.policies.loading import Policies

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
    policy = policies or load_language_pack(experiment.language).policies
    require_ready(
        experiment, workspace, policy, minimum_samples=settings.experiment.minimum_samples
    )
    budget = _budget_of(experiment, workspace)
    adapter = ADAPTERS[experiment.workflow]
    card = load_card(experiment.dataset, root=workspace.datasets)
    index = load_index_rows(card, root=workspace.datasets)
    loaded = _limit_cases(
        CASE_LOADERS[experiment.workflow](experiment.dataset, workspace.datasets),
        experiment.max_cases,
    )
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
    try:
        for condition in experiment.conditions:
            if recording.meter.refusal is not None:
                break
            await _run_condition(
                experiment.mode,
                _Condition(
                    experiment.name, condition.name, applied[condition.name], condition.note_state
                ),
                _Workload(
                    adapter,
                    loaded,
                    settings,
                    workspace.index_database if experiment.needs_index else "",
                    experiment.student,
                    experiment.language,
                ),
                recording,
                gateway,
            )
    finally:
        # 취소로 빠져나가도 어디까지 갔는지는 남깁니다. 안 남기면 돌다 만 실험과 안 돈
        # 실험이 파일에서 똑같아 보입니다.
        _close_record(recording, budget)
        recording.record.write(directory.folder)
    return Outcome(recording.record, directory)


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
    """과금되는 실행의 조건입니다. 재생과 구독 학생은 과금되지 않습니다.

    Raises:
        NotReadyError: 게이트웨이로 나가는데 승인이나 상한이 없습니다.
    """
    if experiment.mode is Mode.REPLAY or experiment.student is Student.CODEX:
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

    student: Student
    language: Language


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
    note_state: str | None = None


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
    """prompt·manifest·meter 를 준비합니다."""
    revision, dirty = code_revision(workspace.repo)
    declared = {
        condition.name: with_prompt_files(condition, workspace.definitions)
        for condition in experiment.conditions
    }
    applied = {name: apply_overrides(policy, each) for name, each in declared.items()}
    record = ExperimentRecord(
        run=experiment.name,
        sequence=sequence,
        kind=experiment.kind.value,
        workflow=experiment.workflow.value,
        variable=experiment.variable.value,
        dataset=experiment.dataset,
        language=experiment.language.value,
        student=(
            f"codex:{settings.codex_student.model}"
            if experiment.student is Student.CODEX
            else Student.GATEWAY.value
        ),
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
        prompt_hash=prompt_hashes(policy.prompt_fallbacks),
        policy_hash=policy_hash(policy),
        conditions={
            condition.name: dict(condition.overrides)
            | ({"note_state": condition.note_state} if condition.note_state else {})
            for condition in experiment.conditions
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
        correspondence=correspondence_of(
            declared, applied, load_language_pack(experiment.language).policies
        ),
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
    return search_label() if experiment.needs_index else SEARCH_DOUBLES[experiment.language]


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
        transport=transport,
        timeout=policy.gateway.request_timeout_seconds,
        base_url=settings.base_url,
        headers={"Authorization": f"Bearer {settings.api_key.get_secret_value()}"},
    ) as client:
        models = CassetteRegistry(
            settings.api_key.get_secret_value() or "benchmark",
            settings.base_url,
            timeout_seconds=policy.gateway.request_timeout_seconds,
            providers=policy.gateway.allowed_providers,
            client=client,
        )
        student = (
            CodexRegistry(workload.settings.codex_student.model, effort=None)
            if workload.student is Student.CODEX
            else models
        )
        index = (
            SearchIndex(workload.index_database, models.embeddings(policy.gateway.embedding))
            if workload.index_database
            else None
        )
        run = RunContext(
            condition.experiment,
            condition.name,
            policy,
            student,  # type: ignore[arg-type]
            workload.settings,
            index,
            note_state=condition.note_state,
            language=workload.language,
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
