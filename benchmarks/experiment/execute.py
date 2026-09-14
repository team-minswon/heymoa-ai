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

from collections.abc import Callable
from contextlib import aclosing
from dataclasses import dataclass, replace
from datetime import date
from typing import Any

import httpx

from benchmarks.budget.ledger import Ledger
from benchmarks.budget.meter import Budget, Meter
from benchmarks.budget.pricing import load_pricing
from benchmarks.cassette.registry import CassetteRegistry
from benchmarks.cassette.store import FileCassette, Mode
from benchmarks.cassette.transport import Touched, build_cassette_transport
from benchmarks.correspondence import correspondence_of
from benchmarks.experiment.adapters import ADAPTERS, Adapter, Loaded, RunContext
from benchmarks.experiment.definition import Experiment
from benchmarks.experiment.manifest import (
    ExperimentRecord,
    call_site_settings,
    code_revision,
    now,
    policy_hash,
    prompt_hashes,
    usage_of,
)
from benchmarks.experiment.overrides import apply_overrides
from benchmarks.experiment.preflight import NotReadyError, Workspace, require_ready
from benchmarks.experiment.recording import ExperimentFolder, folder_name, next_sequence
from heymoa.infrastructure.config.settings import LlmSettings
from heymoa.infrastructure.policies.loading import Policies, load_policies

__all__ = ["Outcome", "run_experiment"]

Gateway = Callable[[], httpx.AsyncBaseTransport]
"""게이트웨이로 실제로 나가는 transport 를 조건마다 새로 만듭니다. 조건이 끝나면 닫힙니다."""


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
    policies: Policies | None = None,
    gateway: Gateway = httpx.AsyncHTTPTransport,
) -> Outcome:
    """정의 하나를 조건마다 돌리고 기록을 남깁니다.

    Raises:
        NotReadyError: 띄우기 전 검사에 걸렸습니다.
    """
    policy = policies or load_policies()
    require_ready(experiment, workspace, policy)
    budget = _budget_of(experiment, workspace)
    adapter = ADAPTERS[experiment.workflow]
    loaded = _limited(adapter.load(experiment.dataset, workspace.datasets), experiment.max_cases)
    sequence = next_sequence(workspace.results)
    directory = ExperimentFolder(workspace.results / folder_name(experiment, sequence, on))
    directory.open(experiment)

    revision, dirty = code_revision(workspace.repo)
    applied = {
        condition.name: apply_overrides(policy, condition.overrides)
        for condition in experiment.conditions
    }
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
        prompt_hash=prompt_hashes(policy.prompt_fallbacks),
        policy_hash=policy_hash(policy),
        conditions={
            condition.name: dict(condition.overrides) for condition in experiment.conditions
        },
        policy_hashes={name: policy_hash(each) for name, each in applied.items()},
        prompt_hashes={
            name: prompt_hashes(each.prompt_fallbacks) for name, each in applied.items()
        },
        call_sites={name: call_site_settings(each) for name, each in applied.items()},
        correspondence=correspondence_of(
            {condition.name: condition.overrides for condition in experiment.conditions},
            applied,
            load_policies(),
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
    try:
        for condition in experiment.conditions:
            if recording.meter.refusal is not None:
                break
            await _run_condition(
                experiment.mode,
                _Condition(experiment.name, condition.name, applied[condition.name]),
                _Workload(adapter, loaded),
                recording,
                gateway,
            )
    finally:
        # 취소로 빠져나가도 어디까지 갔는지는 남깁니다. 안 남기면 돌다 만 실험과 안 돈
        # 실험이 파일에서 똑같아 보입니다.
        _close_record(recording, budget)
        record.write(directory.folder)
    return Outcome(record, directory)


def _budget_of(experiment: Experiment, workspace: Workspace) -> Budget | None:
    """과금되는 실행의 조건입니다. 재생은 과금되지 않습니다.

    Raises:
        NotReadyError: 게이트웨이로 나가는데 승인이나 상한이 없습니다.
    """
    if experiment.mode is Mode.REPLAY:
        return None
    if workspace.paid is None or experiment.max_usd is None:
        raise NotReadyError(("유료 실행의 승인이나 상한이 없습니다",))
    return Budget(
        experiment.max_usd, load_pricing(workspace.paid.pricing), Ledger(workspace.paid.ledger)
    )


def _limited[T](loaded: Loaded[T], max_cases: int | None) -> Loaded[T]:
    """앞에서부터 상한만큼만 남깁니다. 표본을 늘려 가며 비용과 시간을 볼 때 씁니다."""
    return loaded if max_cases is None else replace(loaded, cases=loaded.cases[:max_cases])


@dataclass(frozen=True, slots=True)
class _Workload:
    """무엇을 돌리나입니다. 자리의 adapter 와 읽어 둔 케이스입니다."""

    adapter: Adapter[Any]
    loaded: Loaded[Any]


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


def _close_record(recording: _Recording, budget: Budget | None) -> None:
    """실행이 어떻게 끝났든 기록을 닫습니다."""
    record, meter = recording.record, recording.meter
    # 카세트가 공유라 "무엇이 들었나" 는 이 실험을 안 가립니다. 이 실험이 본 것을 남깁니다.
    record.cassette_hash = recording.touched.digest()
    record.cassette_misses = len(recording.touched.misses)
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
        run = RunContext(condition.experiment, condition.name, policy, models)
        async with aclosing(workload.adapter.rows(workload.loaded, run)) as rows:
            async for row in rows:
                recording.directory.append(row)
                if row["ok"]:
                    recording.record.actual += 1
                else:
                    recording.record.failed += 1
                if recording.meter.refusal is not None:
                    return
