"""실험 하나를 끝까지 돌립니다.

**케이스가 터져도 실험은 계속합니다.** 하나가 실패했다고 멈추면 나머지가 어땠는지 모른 채
다시 돌려야 하고, 그때 앞의 성공까지 다시 삽니다. 실패는 기록에 한 줄로 남고 실행 기록이
그것을 셉니다.

**카세트는 실험끼리 나눠 씁니다.** 키가 요청의 본문이라 같은 프롬프트에 같은 입력이면 실험이
달라도 같은 키입니다. 실험마다 갈라 담으면 실험을 새로 만들 때마다 기준선을 다시 사고, 열 번
돌리면 열 번 냅니다. 조건이 프롬프트나 모델을 바꿔야 새 키가 되고, 그때 사는 것이 실제로
새로 재는 값입니다.

조건의 정책 오버라이드는 기록에만 남기고 아직 적용하지 않습니다. 덮어쓸 자리가 workflow 마다
다릅니다. 그래서 비교 실험은 띄우기 전에 막고, 지금 남기는 값은 두 실험을 나란히 놓을 때
무엇이 달랐어야 하는지를 보여 주는 데까지만 씁니다.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

import httpx

from benchmarks.assembly import subjects
from benchmarks.budget.ledger import BudgetExceededError, BudgetLedger
from benchmarks.budget.meter import Meter
from benchmarks.budget.pricing import SNAPSHOT, Pricing, load_pricing
from benchmarks.cassette.registry import CassetteRegistry
from benchmarks.cassette.store import FileCassette, Mode
from benchmarks.cassette.transport import Touched, build_cassette_transport
from benchmarks.datasets.card import load_card
from benchmarks.datasets.loading import SessionSet, TranscriptSession, load_sessions
from benchmarks.datasets.restore import to_transcript
from benchmarks.experiment.definition import Experiment
from benchmarks.experiment.manifest import (
    ExperimentRecord,
    Tokens,
    code_revision,
    now,
    policy_hash,
    prompt_hashes,
)
from benchmarks.experiment.preflight import Workspace, require_ready
from benchmarks.experiment.recording import ExperimentFolder, folder_name, next_sequence
from heymoa.application.interfaces.analyzer import TranscriptAnalyzer
from heymoa.infrastructure.config.settings import LlmSettings
from heymoa.infrastructure.policies.loading import Policies, load_policies

__all__ = ["Outcome", "run_experiment"]


@dataclass(frozen=True, slots=True)
class Outcome:
    """실험 하나의 결과입니다."""

    record: ExperimentRecord
    directory: ExperimentFolder


async def run_experiment(
    experiment: Experiment, workspace: Workspace, *, on: date, policies: Policies | None = None
) -> Outcome:
    """정의 하나를 조건마다 돌리고 기록을 남깁니다.

    Raises:
        NotReadyError: 띄우기 전 검사에 걸렸습니다.
        BudgetExceededError: 유료 실험이 상한을 넘습니다.
    """
    require_ready(experiment, workspace)
    policy = policies or load_policies()
    sequence = next_sequence(workspace.results)
    directory = ExperimentFolder(workspace.results / folder_name(experiment, sequence, on))
    directory.open(experiment)

    sessions = load_sessions(
        load_card(experiment.dataset, root=workspace.datasets), root=workspace.datasets
    )
    revision, dirty = code_revision(workspace.repo)
    record = ExperimentRecord(
        run=experiment.name,
        sequence=sequence,
        kind=experiment.kind.value,
        workflow=experiment.workflow.value,
        variable=experiment.variable.value,
        dataset=experiment.dataset,
        mode=experiment.mode.value,
        expected=len(experiment.conditions) * len(sessions.sessions),
        code_rev=revision,
        code_dirty=dirty,
        dataset_origin=sessions.origin.value,
        prompt_hash=prompt_hashes(policy.prompt_fallbacks),
        policy_hash=policy_hash(policy),
        conditions={
            condition.name: dict(condition.overrides) for condition in experiment.conditions
        },
        started_at=now(),
    )
    pricing = load_pricing(SNAPSHOT)
    meter = Meter(pricing, cap_usd=_reserve(experiment, workspace))

    cassette = FileCassette(workspace.cassettes)
    touched = Touched()
    try:
        for condition in experiment.conditions:
            await _run_condition(
                experiment,
                condition.name,
                sessions,
                cassette,
                touched,
                directory,
                record,
                policy,
                meter,
            )
    except BudgetExceededError as stopped:
        record.stopped_by = str(stopped)
    finally:
        # 취소로 빠져나가도 이미 쓴 값은 남깁니다. 안 남기면 다음 실행이 남은 예산을
        # 실제보다 많다고 봅니다.
        _close_record(record, meter, touched, pricing, experiment, workspace)
        record.write(directory.folder)
    return Outcome(record, directory)


def _reserve(experiment: Experiment, workspace: Workspace) -> Decimal | None:
    """유료면 자리를 잡고 **아직 쓸 수 있는 값**을 돌려줍니다.

    상한이 아니라 잔액입니다. 예약은 이름당 하나라, 상한을 돌려주면 같은 실험을 다시 돌릴
    때마다 상한을 통째로 새로 받습니다.
    """
    if not experiment.paid.enabled or experiment.paid.max_usd is None:
        return None
    path = workspace.results / "ledger.json"
    ledger = BudgetLedger.read(
        path, total_usd=workspace.total_usd, max_experiments=workspace.max_experiments
    )
    ledger.reserve(experiment.name, Decimal(experiment.paid.max_usd))
    ledger.write(path)
    return ledger.remaining(experiment.name)


def _close_record(
    record: ExperimentRecord,
    meter: Meter,
    touched: Touched,
    pricing: Pricing,
    experiment: Experiment,
    workspace: Workspace,
) -> None:
    """실행이 어떻게 끝났든 기록을 닫습니다."""
    # 카세트가 공유라 "무엇이 들었나" 는 이 실험을 안 가립니다. 이 실험이 본 것을 남깁니다.
    record.cassette_hash = touched.digest()
    record.cassette_misses = len(touched.misses)
    record.pricing_hash = pricing.fingerprint
    record.aborted = record.expected - record.actual - record.failed
    if record.aborted and not record.stopped_by:
        record.stopped_by = "실행이 끝나기 전에 멈췄습니다"
    _record_cost(record, meter, experiment, workspace)
    record.finished_at = now()


def _record_cost(
    record: ExperimentRecord, meter: Meter, experiment: Experiment, workspace: Workspace
) -> None:
    """쓴 토큰과 값을 기록과 원장에 남깁니다.

    **추정치를 실비 칸에 적지 않습니다.** 단가표에 없는 모델이 하나라도 섞이면 값을 비웁니다 —
    덜 센 값이 비용 칸에 있으면 그것을 실비로 읽습니다.
    """
    record.tokens = Tokens(
        input=meter.input_tokens,
        cache_read=meter.cache_read_tokens,
        cache_write=meter.cache_write_tokens,
        reasoning=meter.reasoning_tokens,
        output=meter.output_tokens,
    )
    record.estimated_usd = f"{meter.spent_usd:.6f}" if meter.is_priced else ""
    if not experiment.paid.enabled:
        return
    path = workspace.results / "ledger.json"
    ledger = BudgetLedger.read(
        path, total_usd=workspace.total_usd, max_experiments=workspace.max_experiments
    )
    ledger.record(experiment.name, meter.spent_usd)
    ledger.write(path)


async def _run_condition(
    experiment: Experiment,
    condition: str,
    sessions: SessionSet,
    cassette: FileCassette,
    touched: Touched,
    directory: ExperimentFolder,
    record: ExperimentRecord,
    policy: Policies,
    meter: Meter,
) -> None:
    settings = LlmSettings()
    inner = None if experiment.mode is Mode.REPLAY else httpx.AsyncHTTPTransport()
    async with httpx.AsyncClient(
        transport=build_cassette_transport(experiment.mode, cassette, inner, touched, meter),
        timeout=policy.gateway.request_timeout_seconds,
    ) as client:
        models = CassetteRegistry(
            settings.api_key.get_secret_value() or "benchmark",
            settings.base_url,
            timeout_seconds=policy.gateway.request_timeout_seconds,
            providers=policy.gateway.allowed_providers,
            client=client,
        )
        async with subjects(sessions.sessions, models=models, policies=policy) as built:
            for session in sessions.sessions:
                # 상한을 채운 것을 케이스 안에서는 못 봅니다. SDK 가 transport 의 예외를
                # 연결 실패로 감싸고 `_run_case` 가 그것을 실패 한 줄로 바꿉니다.
                meter.require_call_room()
                row = await _run_case(experiment, condition, session, built.analyzer)
                directory.append(row)
                if row["ok"]:
                    record.actual += 1
                else:
                    record.failed += 1


async def _run_case(
    experiment: Experiment, condition: str, session: TranscriptSession, analyzer: TranscriptAnalyzer
) -> dict[str, Any]:
    """케이스 하나입니다. 무엇이 터졌는지를 기록에 남기고 실험은 계속합니다."""
    row: dict[str, Any] = {
        "condition": condition,
        "session_id": session.session_id,
        "workflow": experiment.workflow.value,
    }
    try:
        result = await analyzer.analyze(
            to_transcript(session), run_key=f"{experiment.name}-{condition}-{session.session_id}"
        )
    except Exception as error:  # noqa: BLE001 — 무엇이 터졌든 기록에 남기고 계속합니다.
        return row | {"ok": False, "error": f"{type(error).__name__}: {error}"}
    return row | {
        "ok": True,
        "sections": {
            name: [item.content for item in items] for name, items in result.sections.items()
        },
    }
