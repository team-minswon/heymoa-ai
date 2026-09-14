"""실험 하나를 끝까지 돌립니다.

손으로 만든 응답이라 케이스는 파싱에서 터집니다. 여기서 보는 것은 **터져도 흐름이 끝까지
가는가** 와 **같은 입력이 같은 기록을 남기는가** 입니다. 실패를 안 세면 열 건 중 셋이 터진
실험과 세 건만 돌린 실험이 파일에서 똑같아 보입니다.
"""

import asyncio
import json
import subprocess
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from benchmarks.budget.ledger import Ledger, LedgerEntry, Role
from benchmarks.budget.pricing import load_pricing
from benchmarks.cassette.store import FileCassette, Reply, key_of
from benchmarks.experiment.definition import Experiment
from benchmarks.experiment.execute import Outcome, run_experiment
from benchmarks.experiment.preflight import NotReadyError, PaidRun, Workspace
from heymoa.infrastructure.policies.loading import Policies, load_policies
from tests.paths import DATASETS, ROOT
from tests.unit.benchmarks.gateway import SseGateway

EXAMPLE = ROOT / "benchmarks" / "experiment" / "examples" / "analysis-prompt.yaml"
ON = date(2026, 9, 10)

_PRICING = """\
as_of: '2026-09-12'
source_url: https://example.test/pricing
models:
  openai/gpt-5.6-luna:
    input_per_million: '1'
    cached_input_per_million: '0.1'
    output_per_million: '2'
    cache_write_per_million: '1'
"""


def _policies() -> Policies:
    """재시도와 대기를 없앤 정책입니다.

    카세트에 없는 키라 케이스가 전부 터지는데, 배포값은 한 번 더 부르고 기다립니다. 여기서
    보려는 것은 흐름이지 실패 정책이 아니라 그 대기를 뺍니다.
    """
    policy = load_policies()
    analysis = policy.analysis.model_validate(
        policy.analysis.model_dump()
        | {"limits": policy.analysis.limits.model_dump() | {"retry": 0}}
    )
    return replace(policy, analysis=analysis)


def _experiment(**overrides: object) -> Experiment:
    """탐색으로 돌립니다. 비교의 판정 기준은 여기서 다루지 않습니다."""
    overrides.setdefault("kind", "probe")
    return Experiment.model_validate(
        dict(yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))) | overrides
    )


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


def _workspace(tmp_path: Path, *, with_cassette: bool = True) -> Workspace:
    repo = tmp_path / "repo"
    _git("init", "-q", str(repo))
    _git("commit", "-q", "--allow-empty", "-m", "x", cwd=repo)
    cassettes = tmp_path / "cassettes"
    if with_cassette:
        FileCassette(cassettes).save(key_of("POST", "/v1/responses", b"x"), Reply(200, {}, b"{}"))
    return Workspace(
        repo=repo, datasets=DATASETS, cassettes=cassettes, results=tmp_path / "results"
    )


def _paid_workspace(tmp_path: Path, *, already_spent: str | None = None) -> Workspace:
    pricing = tmp_path / "pricing.yaml"
    pricing.write_text(_PRICING, encoding="utf-8")
    ledger = tmp_path / "ledger.jsonl"
    if already_spent is not None:
        Ledger(ledger).append(
            LedgerEntry(
                "analysis-prompt",
                0,
                Role.PRODUCT,
                "openai/gpt-5.6-luna",
                0,
                0,
                0,
                0,
                0,
                Decimal(already_spent),
                None,
            )
        )
    paid = PaidRun(pricing=pricing, ledger=ledger)
    return replace(_workspace(tmp_path, with_cassette=False), paid=paid)


@pytest.fixture(scope="module")
def outcome(tmp_path_factory: pytest.TempPathFactory) -> Outcome:
    """한 번 돌린 결과를 나눠 씁니다. 실험 하나를 세우는 데 그래프 조립이 붙어서, 테스트마다
    다시 돌리면 단위 테스트가 분 단위가 됩니다. 읽기만 하므로 서로 안 섞입니다."""
    tmp_path = tmp_path_factory.mktemp("once")
    return asyncio.run(
        run_experiment(_experiment(), _workspace(tmp_path), on=ON, policies=_policies())
    )


def test_케이스가_터져도_끝까지_간다(outcome: Outcome) -> None:
    assert outcome.record.finished_at is not None


def test_조건마다_케이스를_돈다(outcome: Outcome) -> None:
    assert len(outcome.directory.rows()) == outcome.record.expected


def test_실패를_센다(outcome: Outcome) -> None:
    assert outcome.record.failed == outcome.record.expected


def test_실패한_실험은_통과가_아니다(outcome: Outcome) -> None:
    assert not outcome.record.ok


def test_정의를_스냅숏으로_남긴다(outcome: Outcome) -> None:
    saved = yaml.safe_load(
        (outcome.directory.folder / "definition.yaml").read_text(encoding="utf-8")
    )
    assert saved["name"] == "analysis-prompt"


def test_실행_조건을_기록에_남긴다(outcome: Outcome) -> None:
    saved = json.loads((outcome.directory.folder / "manifest.json").read_text(encoding="utf-8"))
    assert saved["policy_hash"]


def test_과금되지_않는_실행의_비용은_0이_아니라_과금_없음이다(outcome: Outcome) -> None:
    assert outcome.record.usage["product"]["estimated_usd"] == "과금 없음"


def test_과금되지_않는_실행의_상한은_과금_없음이다(outcome: Outcome) -> None:
    assert outcome.record.cap_usd == "과금 없음"


def test_조건마다_모델_설정을_남긴다(outcome: Outcome) -> None:
    assert outcome.record.call_sites["candidate"][0]["model"]


async def test_덮어쓴_조건은_기준선과_다른_요청을_보낸다(outcome: Outcome, tmp_path: Path) -> None:
    """덮어쓰기를 뺀 같은 실험보다 재생할 응답이 없던 요청 키가 많아야 후보가 바뀐 정책으로 돈 것입니다."""
    unchanged = _experiment(conditions=[{"name": "baseline"}, {"name": "candidate"}])
    same = await run_experiment(unchanged, _workspace(tmp_path), on=ON, policies=_policies())
    assert outcome.record.cassette_misses > same.record.cassette_misses


async def test_프롬프트만_덮어쓴_조건도_기준선과_다른_지문을_남긴다(tmp_path: Path) -> None:
    experiment = _experiment(
        conditions=[
            {"name": "baseline"},
            {"name": "candidate", "overrides": {"prompt_fallbacks.analysis/overview": "다른 지시"}},
        ]
    )
    run = await run_experiment(experiment, _workspace(tmp_path), on=ON, policies=_policies())
    hashes = run.record.prompt_hashes
    assert hashes["baseline"] != hashes["candidate"]


async def test_같은_입력이_같은_기록을_남긴다(tmp_path: Path) -> None:
    once = await run_experiment(
        _experiment(), _workspace(tmp_path / "a"), on=ON, policies=_policies()
    )
    twice = await run_experiment(
        _experiment(), _workspace(tmp_path / "b"), on=ON, policies=_policies()
    )
    assert once.directory.rows() == twice.directory.rows()


async def test_카세트가_없으면_안_뜬다(tmp_path: Path) -> None:
    with pytest.raises(NotReadyError, match="카세트"):
        await run_experiment(
            _experiment(), _workspace(tmp_path, with_cassette=False), on=ON, policies=_policies()
        )


@pytest.fixture(scope="module")
def exhausted(tmp_path_factory: pytest.TempPathFactory) -> tuple[Outcome, SseGateway]:
    """상한을 이미 다 쓴 이름으로 다시 띄운 유료 실행입니다."""
    tmp_path = tmp_path_factory.mktemp("exhausted")
    gateway = SseGateway()
    outcome = asyncio.run(
        run_experiment(
            _experiment(mode="record", max_usd="1"),
            _paid_workspace(tmp_path, already_spent="1"),
            on=ON,
            policies=_policies(),
            gateway=lambda: gateway,
        )
    )
    return outcome, gateway


def test_상한을_다_쓴_이름은_게이트웨이로_안_나간다(exhausted: tuple[Outcome, SseGateway]) -> None:
    assert exhausted[1].calls == 0


def test_상한을_다_쓴_이름은_멈춘_이유를_남긴다(exhausted: tuple[Outcome, SseGateway]) -> None:
    assert "상한" in exhausted[0].record.stopped_by


def test_멈춘_뒤의_케이스는_못_돈_것으로_센다(exhausted: tuple[Outcome, SseGateway]) -> None:
    assert exhausted[0].record.aborted > 0


@pytest.fixture(scope="module")
def billed(tmp_path_factory: pytest.TempPathFactory) -> tuple[Outcome, Path]:
    """잔액이 넉넉한 유료 실행입니다."""
    tmp_path = tmp_path_factory.mktemp("billed")
    workspace = _paid_workspace(tmp_path)
    outcome = asyncio.run(
        run_experiment(
            _experiment(mode="record", max_usd="5"),
            workspace,
            on=ON,
            policies=_policies(),
            gateway=SseGateway,
        )
    )
    assert workspace.paid is not None
    return outcome, workspace.paid.pricing


def test_유료_실행은_단가표_지문을_남긴다(billed: tuple[Outcome, Path]) -> None:
    assert billed[0].record.pricing_hash == load_pricing(billed[1]).fingerprint


def test_유료_실행은_상한을_남긴다(billed: tuple[Outcome, Path]) -> None:
    assert billed[0].record.cap_usd == "5"


def test_원장의_합이_기록의_추정_비용과_같다(billed: tuple[Outcome, Path]) -> None:
    spent = Ledger(billed[1].with_name("ledger.jsonl")).spent_by("analysis-prompt")
    assert spent == Decimal(str(billed[0].record.usage["product"]["estimated_usd"]))


async def test_케이스_수_상한만큼만_돈다(tmp_path: Path) -> None:
    run = await run_experiment(
        _experiment(max_cases=1), _workspace(tmp_path), on=ON, policies=_policies()
    )
    assert run.record.expected == len(run.record.conditions)


async def test_채팅_실험도_케이스마다_한_줄을_남긴다(tmp_path: Path) -> None:
    experiment = _experiment(
        workflow="chat",
        dataset="chatbot-golden-11",
        conditions=[{"name": "baseline"}],
        max_cases=2,
    )
    run = await run_experiment(experiment, _workspace(tmp_path), on=ON, policies=_policies())
    assert len(run.directory.rows()) == 2


def test_선언_없이_주입한_정책은_동작_같음이_아니다(outcome: Outcome) -> None:
    """재시도를 뺀 정책을 덮어쓰기 선언 없이 주입했습니다. 제품 동작으로 읽으면 안 됩니다."""
    assert outcome.record.correspondence["baseline"] == "선언 안 된 차이: 정책"


async def test_실시간_실험도_회의마다_한_줄을_남긴다(tmp_path: Path) -> None:
    experiment = _experiment(workflow="live", conditions=[{"name": "baseline"}], max_cases=1)
    run = await run_experiment(experiment, _workspace(tmp_path), on=ON, policies=_policies())
    assert len(run.directory.rows()) == 1
