"""실험 실행 명령입니다."""

import argparse
import asyncio
import os
from datetime import UTC, datetime
from pathlib import Path

import yaml

from benchmarks.cassette.store import Mode
from benchmarks.commands.judging import add_billing, build_paid_run
from benchmarks.experiment.definition import Experiment, load_experiment
from benchmarks.experiment.preflight import NotReadyError, Workspace
from benchmarks.experiment.runner import Outcome, run_experiment
from benchmarks.report.comparison.compare import ReportError
from benchmarks.settings import BenchmarkEnv, BenchmarkSettings
from benchmarks.storage.archive import ResultArchive
from benchmarks.storage.commands import confirm_remote_access, upload_results
from benchmarks.storage.errors import StorageError


def add_run(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("definition", type=Path)
    parser.add_argument(
        "--mode",
        choices=[item.value for item in Mode],
        default=None,
        help="정의의 모드를 덮어씁니다",
    )
    add_billing(parser, approves="게이트웨이로 나가 과금되는 실행을 승인합니다")
    parser.add_argument("--repo", type=Path, default=Path())
    parser.add_argument("--datasets", type=Path, default=None)
    parser.add_argument("--cassettes", type=Path, default=None)
    parser.add_argument("--results", type=Path, default=None)
    parser.add_argument(
        "--execution-ledger",
        type=Path,
        default=_default_execution_ledger(),
        help="candidate 실행의 차단·시작·종료를 적는 단일 원장입니다",
    )
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace, settings: BenchmarkSettings, archive: ResultArchive) -> int:
    try:
        prepared = _prepare(args, settings, archive)
        if prepared is None:
            return 2
        experiment, workspace = prepared
        outcome = asyncio.run(
            run_experiment(
                experiment,
                workspace,
                on=datetime.now(UTC).date(),
                settings=settings,
                archive=archive,
            )
        )
    except (OSError, ValueError, yaml.YAMLError, NotReadyError, ReportError, StorageError) as error:
        print(error)
        return 2
    _print_outcome(outcome)
    return upload_results(
        archive,
        outcome.directory.folder,
        0 if outcome.record.ok else 1,
        cassettes=workspace.cassettes,
        datasets=workspace.datasets,
    )


def _print_outcome(outcome: Outcome) -> None:
    print(f"{outcome.directory.folder}")
    print(
        f"기대 {outcome.record.expected} · 나옴 {outcome.record.actual} · "
        f"실패 {outcome.record.failed}"
    )
    if outcome.record.stopped_by:
        print(f"멈춤: {outcome.record.stopped_by}")


def _prepare(
    args: argparse.Namespace, settings: BenchmarkSettings, archive: ResultArchive
) -> tuple[Experiment, Workspace] | None:
    experiment = load_experiment(args.definition)
    if args.mode is not None:
        experiment = experiment.model_copy(update={"mode": Mode(args.mode)})
    if experiment.mode is not Mode.REPLAY and args.paid and not confirm_remote_access(archive):
        return None
    paths = settings.paths
    workspace = Workspace(
        repo=args.repo,
        datasets=args.datasets or paths.datasets,
        cassettes=args.cassettes or paths.cassettes,
        results=args.results or paths.results,
        definitions=args.definition.parent,
        paid=build_paid_run(args, settings) if args.paid else None,
        execution_ledger=args.execution_ledger,
        index_database=BenchmarkEnv().index_database_url,
    )
    return experiment, workspace


def _default_execution_ledger() -> Path:
    data = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(data) / "heymoa" / "benchmarks" / "execution-ledger.jsonl"
