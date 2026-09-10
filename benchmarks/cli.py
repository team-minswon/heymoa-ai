"""실험을 띄웁니다.

`python -m benchmarks` 로 부릅니다. `pyproject` 의 script 로 등록하지 않습니다 — 등록하려면
이 패키지를 wheel 에 넣어야 하고, 그러면 제품 이미지에 실험 코드가 들어갑니다.
"""

import argparse
import asyncio
from datetime import UTC, datetime
from pathlib import Path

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
        help="정의의 모드를 덮어씁니다",
    )
    _add_workspace(run)
    return _run(parser.parse_args(argv))


def _add_workspace(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--repo", type=Path, default=Path())
    parser.add_argument("--datasets", type=Path, default=Path("datasets"))
    parser.add_argument("--cassettes", type=Path, default=_DEFAULT_CASSETTES)
    parser.add_argument("--results", type=Path, default=_DEFAULT_RESULTS)


def _run(args: argparse.Namespace) -> int:
    experiment = load_experiment(args.definition)
    if args.mode is not None:
        experiment = experiment.model_copy(update={"mode": Mode(args.mode)})
    workspace = Workspace(
        repo=args.repo, datasets=args.datasets, cassettes=args.cassettes, results=args.results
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
