"""판정자 호출 CLI의 옵션·예산·발행을 조립합니다."""

import argparse
import os
from decimal import Decimal
from pathlib import Path

from benchmarks.budget.meter import Budget
from benchmarks.budget.pricing import UnknownModelError
from benchmarks.experiment.preflight import PaidRun
from benchmarks.settings import BenchmarkSettings, JudgeSource
from benchmarks.storage.archive import ResultArchive
from benchmarks.storage.commands import upload_results
from heymoa.infrastructure.config.settings import LlmSettings


def add_billing(parser: argparse.ArgumentParser, *, approves: str) -> None:
    parser.add_argument("--paid", action="store_true", help=approves)
    parser.add_argument("--pricing", type=Path, default=None, help="값을 매길 단가 스냅숏입니다")
    parser.add_argument(
        "--ledger", type=Path, default=_default_ledger(), help="유료 호출을 적는 원장입니다"
    )


def add_judge_options(parser: argparse.ArgumentParser) -> None:
    add_billing(parser, approves="판정자 호출의 과금을 승인합니다")
    parser.add_argument(
        "--max-usd",
        type=Decimal,
        default=None,
        help="판정자 호출이 쓸 수 있는 USD. 실비로 세고 실비가 없는 호출은 추정으로 셉니다. 게이트웨이 판정자를 부르면 필수입니다",
    )
    parser.add_argument("--judge-model", default=None, help="설정의 판정자 모델을 덮어씁니다")
    parser.add_argument(
        "--judge-source",
        type=JudgeSource,
        choices=list(JudgeSource),
        default=None,
        help="설정의 판정자 출처(gateway·codex·decisions)를 덮어씁니다. codex 면 과금되지 않습니다",
    )
    parser.add_argument("--datasets", type=Path, default=None)


def build_paid_run(args: argparse.Namespace, settings: BenchmarkSettings) -> PaidRun:
    return PaidRun(pricing=args.pricing or settings.pricing.snapshot, ledger=args.ledger)


def with_judge_model(args: argparse.Namespace, settings: BenchmarkSettings) -> BenchmarkSettings:
    """명령의 판정자 출처와 모델을 설정에 덮습니다. 모델은 쓰는 출처의 등급 판정자 자리에 갑니다.

    Raises:
        ValueError: 명령으로만 결정 출처로 바꾸고 결정 모델을 안 줬습니다. 설정의 판정자는 다른 출처의 모델이라
            단위마다 결측이 됩니다. 설정 자체가 결정 출처면 설정의 모델을 씁니다.
    """
    switched = args.judge_source is JudgeSource.DECISIONS
    if switched and settings.judge_source is not JudgeSource.DECISIONS and args.judge_model is None:
        raise ValueError("--judge-source decisions 는 --judge-model 로 결정 모델을 적어야 합니다")
    if args.judge_source is not None:
        settings = settings.model_copy(update={"judge_source": args.judge_source})
    if args.judge_model is None:
        return settings
    if settings.judge_source is JudgeSource.CODEX:
        codex = settings.codex_judge.model_copy(update={"model": args.judge_model})
        return settings.model_copy(update={"codex_judge": codex})
    judge = settings.judge.model_copy(update={"model": args.judge_model})
    return settings.model_copy(update={"judge": judge})


def is_gateway_free(settings: BenchmarkSettings) -> bool:
    """등급·주장 판정자가 모두 게이트웨이 밖(Codex)에서 답하는가입니다. 그러면 과금 승인이 필요 없습니다."""
    return settings.judge_source is JudgeSource.CODEX


def build_judge_budget(args: argparse.Namespace, settings: BenchmarkSettings) -> Budget | None:
    if not args.paid:
        print("판정자를 불러 과금됩니다. --paid 로 승인해야 뜹니다")
        return None
    if args.max_usd is None:
        print("판정자를 부르려면 --max-usd 로 상한을 적어야 합니다")
        return None
    if settings.judge_source is JudgeSource.DECISIONS and not _has_gateway(LlmSettings()):
        print("결정 판정자를 부르려면 GATEWAY_BASE_URL 과 LLM_API_KEY 가 있어야 합니다")
        return None
    budget = build_paid_run(args, settings).to_budget(args.max_usd)
    # Codex 판정자는 게이트웨이를 안 지나 단가가 없습니다. 앵커 주석은 따로 확인합니다.
    billed = {settings.judge.model, settings.claim_judge.model}
    try:
        for model in billed if settings.judge_source is not JudgeSource.CODEX else ():
            budget.pricing.require_rate(model)
    except UnknownModelError as error:
        print(error)
        return None
    return budget


def _has_gateway(gateway: LlmSettings) -> bool:
    """게이트웨이 주소와 키가 있는가입니다. 없이 나가면 거절 응답에 사용량이 없어 그 실험 이름의 원장이 막힙니다."""
    return bool(gateway.base_url.strip() and gateway.api_key.get_secret_value().strip())


def upload_judged(
    archive: ResultArchive,
    args: argparse.Namespace,
    settings: BenchmarkSettings,
    code: int,
) -> int:
    return upload_results(
        archive,
        args.folder,
        code,
        cassettes=settings.paths.cassettes,
        datasets=args.datasets or settings.paths.datasets,
    )


def _default_ledger() -> Path:
    data = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(data) / "heymoa" / "benchmarks" / "ledger.jsonl"
