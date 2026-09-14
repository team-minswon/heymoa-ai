"""판정자 호출 CLI의 옵션·예산·발행을 조립합니다."""

import argparse
import os
from decimal import Decimal
from pathlib import Path

from benchmarks.budget.meter import Budget
from benchmarks.budget.pricing import UnknownModelError
from benchmarks.experiment.preflight import PaidRun
from benchmarks.settings import BenchmarkSettings
from benchmarks.storage.archive import ResultArchive
from benchmarks.storage.commands import upload_results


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
        help="판정자 호출이 쓸 수 있는 추정 USD. 판정자를 부르면 필수입니다",
    )
    parser.add_argument("--judge-model", default=None, help="설정의 판정자 모델을 덮어씁니다")
    parser.add_argument("--datasets", type=Path, default=None)


def build_paid_run(args: argparse.Namespace, settings: BenchmarkSettings) -> PaidRun:
    return PaidRun(pricing=args.pricing or settings.pricing.snapshot, ledger=args.ledger)


def with_judge_model(args: argparse.Namespace, settings: BenchmarkSettings) -> BenchmarkSettings:
    if args.judge_model is None:
        return settings
    judge = settings.judge.model_copy(update={"model": args.judge_model})
    return settings.model_copy(update={"judge": judge})


def build_judge_budget(args: argparse.Namespace, settings: BenchmarkSettings) -> Budget | None:
    if not args.paid:
        print("판정자를 불러 과금됩니다. --paid 로 승인해야 뜹니다")
        return None
    if args.max_usd is None:
        print("판정자를 부르려면 --max-usd 로 상한을 적어야 합니다")
        return None
    budget = build_paid_run(args, settings).to_budget(args.max_usd)
    try:
        for model in {settings.judge.model, settings.claim_judge.model}:
            budget.pricing.require_rate(model)
    except UnknownModelError as error:
        print(error)
        return None
    return budget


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
