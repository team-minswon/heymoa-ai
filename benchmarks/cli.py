"""실험을 띄우고 예산을 봅니다.

`python -m benchmarks` 로 부릅니다. `pyproject` 의 script 로 등록하지 않습니다 — 등록하려면
이 패키지를 wheel 에 넣어야 하고, 그러면 제품 이미지에 실험 코드가 들어갑니다.
"""

import argparse
import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from benchmarks.budget.ledger import BudgetLedger
from benchmarks.cassette.store import Mode
from benchmarks.experiment.definition import load_experiment
from benchmarks.experiment.execute import run_experiment
from benchmarks.experiment.preflight import NotReadyError, Workspace

__all__ = ["main"]

_DEFAULT_RESULTS = Path("benchmarks/results")
_DEFAULT_CASSETTES = Path("benchmarks/cassettes")


def main(argv: list[str] | None = None) -> int:
    """종료 코드를 돌려줍니다. 0 이 아니면 실험이 안 떴거나 실패로 끝난 것입니다."""
    parser = argparse.ArgumentParser(prog="benchmarks", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="실험 하나를 띄웁니다")
    run.add_argument("definition", type=Path)
    run.add_argument(
        "--mode",
        choices=[item.value for item in Mode],
        default=None,
        help="정의의 모드를 덮어씁니다. 유료로 나가려면 --paid 도 함께 줍니다",
    )
    run.add_argument(
        "--paid",
        action="store_true",
        help="유료 호출을 허용합니다. **정의에도 켜져 있어야 나갑니다** — 둘 다 있어야 하는 "
        "이유는 실수로 과금되는 실행을 한 손으로 못 만들게 하려는 것입니다",
    )
    _add_workspace(run)

    ledger = commands.add_parser("ledger", help="예산 원장을 봅니다")
    ledger.add_argument("--results", type=Path, default=_DEFAULT_RESULTS)

    args = parser.parse_args(argv)
    if args.command == "ledger":
        return _show_ledger(args.results)
    return _run(args)


def _add_workspace(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--repo", type=Path, default=Path())
    parser.add_argument("--datasets", type=Path, default=Path("datasets"))
    parser.add_argument("--cassettes", type=Path, default=_DEFAULT_CASSETTES)
    parser.add_argument("--results", type=Path, default=_DEFAULT_RESULTS)
    parser.add_argument("--total-usd", default="0")
    parser.add_argument("--max-experiments", type=int, default=0)


def _run(args: argparse.Namespace) -> int:
    experiment = load_experiment(args.definition)
    if args.mode is not None:
        experiment = experiment.model_copy(update={"mode": Mode(args.mode)})
    if experiment.paid.enabled and not args.paid:
        print("정의가 유료인데 --paid 가 없습니다. 나가지 않습니다")
        return 2
    workspace = Workspace(
        repo=args.repo,
        datasets=args.datasets,
        cassettes=args.cassettes,
        results=args.results,
        total_usd=Decimal(args.total_usd),
        max_experiments=args.max_experiments,
    )
    try:
        outcome = asyncio.run(run_experiment(experiment, workspace, on=datetime.now(UTC).date()))
    except NotReadyError as error:
        print(error)
        return 2
    print(f"{outcome.directory.folder}")
    print(
        f"기대 {outcome.record.expected} · 나옴 {outcome.record.actual} · "
        f"실패 {outcome.record.failed}"
    )
    return 0 if outcome.record.ok else 1


def _show_ledger(results: Path) -> int:
    ledger = BudgetLedger.read(results / "ledger.json", total_usd=Decimal("0"), max_experiments=0)
    if not ledger.reservations:
        print("유료로 돈 실험이 없습니다")
        return 0
    for name, held in sorted(ledger.reservations.items()):
        print(f"{name}: 잡은 값 {held} USD · 쓴 값 {ledger.spent.get(name, Decimal(0))} USD")
    return 0
