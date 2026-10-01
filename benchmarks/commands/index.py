"""채팅 실험의 실물 색인을 미리 채우는 명령입니다.

실험은 케이스마다 색인을 채우며 돌지만, 그러면 임베딩을 사려고 채팅 모델까지 불러야 합니다. 이 명령은
임베딩만 부릅니다. 녹음 모드로 한 번 채우면 그 응답이 카세트에 남아, DB 를 지운 뒤에도 재생 모드로
과금 없이 다시 채웁니다.
"""

import argparse
import asyncio
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import yaml

from benchmarks.budget.ledger import Role
from benchmarks.budget.meter import Budget, Meter
from benchmarks.cassette.registry import CassetteRegistry
from benchmarks.cassette.store import FileCassette, Mode
from benchmarks.cassette.transport import Gateway, build_cassette_transport
from benchmarks.chat.cases import ChatCase
from benchmarks.chat.runtime.indexed_search import open_case_index
from benchmarks.commands.judging import add_billing, build_paid_run
from benchmarks.experiment.definition import Experiment, Workflow, load_experiment
from benchmarks.experiment.workflows.chat import load_chat_cases
from benchmarks.settings import BenchmarkEnv, BenchmarkSettings
from benchmarks.storage.archive import ResultArchive
from heymoa.infrastructure.config.settings import LlmSettings
from heymoa.infrastructure.policies.loading import Policies, load_policies

_SEQUENCE = 0
"""원장에 적을 실행 번호입니다. 색인은 실험 회차가 아니라서 0 으로 둡니다. 비용은 실험 이름의 상한에서 빠집니다."""


def add_index(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("definition", type=Path, help="`needs_index: true` 인 채팅 실험 정의입니다")
    parser.add_argument(
        "--mode",
        choices=[item.value for item in Mode],
        default=None,
        help="정의의 모드를 덮어씁니다. 재생이면 카세트로만 채웁니다",
    )
    add_billing(parser, approves="임베딩 호출의 과금을 승인합니다")
    parser.add_argument("--datasets", type=Path, default=None)
    parser.add_argument("--cassettes", type=Path, default=None)
    parser.set_defaults(handler=index)


@dataclass
class IndexReport:
    """채운 결과입니다. 실패한 케이스가 있으면 명령이 0 이 아닌 값으로 끝납니다."""

    cases: int = 0
    failures: list[str] = field(default_factory=list)
    stopped_by: str | None = None


def index(args: argparse.Namespace, settings: BenchmarkSettings, archive: ResultArchive) -> int:
    try:
        experiment = load_experiment(args.definition)
    except (OSError, ValueError, yaml.YAMLError) as error:
        print(error)
        return 2
    mode = Mode(args.mode) if args.mode else experiment.mode
    database_url = BenchmarkEnv().index_database_url
    llm = LlmSettings()
    problem = _problem_of(experiment, database_url, llm)
    if problem:
        print(problem)
        return 2
    budget: Budget | None = None
    if mode is not Mode.REPLAY:
        if not args.paid or experiment.max_usd is None:
            print("게이트웨이로 나가는 색인은 --paid 승인과 정의의 max_usd 가 있어야 합니다")
            return 2
        budget = build_paid_run(args, settings).to_budget(experiment.max_usd)
    meter = Meter(experiment.name, _SEQUENCE, budget)
    cases = load_chat_cases(experiment.dataset, args.datasets or settings.paths.datasets).cases
    report = asyncio.run(
        fill_index(
            [case for _, case in cases[: experiment.max_cases]],
            mode=mode,
            cassette=FileCassette(args.cassettes or settings.paths.cassettes),
            meter=meter,
            database_url=database_url,
            line_interval_ms=settings.chat.note_line_interval_ms,
            llm=llm,
        )
    )
    _print_report(report, meter)
    return 0 if not report.failures and report.stopped_by is None else 1


def _problem_of(experiment: Experiment, database_url: str, llm: LlmSettings) -> str:
    if experiment.workflow is not Workflow.CHAT or not experiment.needs_index:
        return "실물 색인은 `needs_index: true` 인 채팅 실험만 채웁니다"
    if not database_url:
        return "색인을 올릴 DB 가 없습니다. BENCHMARK_INDEX_DATABASE_URL 을 주세요"
    # 카세트 키에 게이트웨이 경로가 들어가서, 재생도 녹음 때와 같은 주소여야 찾습니다.
    if not llm.base_url:
        return "GATEWAY_BASE_URL 이 비었습니다. 녹음 때와 같은 게이트웨이 주소를 주세요"
    return ""


async def fill_index(
    cases: list[ChatCase],
    *,
    mode: Mode,
    cassette: FileCassette,
    meter: Meter,
    database_url: str,
    line_interval_ms: int,
    llm: LlmSettings,
    policies: Policies | None = None,
    gateway: Gateway = httpx.AsyncHTTPTransport,
) -> IndexReport:
    """케이스 회의록을 색인에 채웁니다. 한 케이스가 터져도 나머지는 채웁니다."""
    policy = policies or load_policies()
    inner = None if mode is Mode.REPLAY else gateway()
    transport = build_cassette_transport(mode, cassette, inner, meter=meter)
    report = IndexReport()
    async with httpx.AsyncClient(
        transport=transport, timeout=policy.gateway.request_timeout_seconds
    ) as client:
        models = CassetteRegistry(
            llm.api_key.get_secret_value() or "benchmark",
            llm.base_url,
            timeout_seconds=policy.gateway.request_timeout_seconds,
            providers=policy.gateway.allowed_providers,
            client=client,
        )
        embeddings = models.embeddings(policy.gateway.embedding)
        async with open_case_index(database_url, embeddings, policy, line_interval_ms) as opened:
            for case in cases:
                if meter.refusal is not None:
                    report.stopped_by = meter.refusal
                    break
                try:
                    await opened.search_for(case)
                except Exception as error:  # noqa: BLE001 — 실패를 세고 다음 케이스로 갑니다.
                    report.failures.append(f"{case.name}: {type(error).__name__}: {error}")
                report.cases += 1
    return report


def _print_report(report: IndexReport, meter: Meter) -> None:
    tally = meter.tallies[Role.PRODUCT]
    print(f"케이스 {report.cases} · 임베딩 호출 {tally.calls} · 입력 토큰 {tally.input_tokens}")
    print(f"추정 {tally.estimated_usd} USD · 실비 {tally.actual_usd} USD")
    for failure in report.failures:
        print(f"실패: {failure}")
    if report.stopped_by:
        print(f"멈춤: {report.stopped_by}")
