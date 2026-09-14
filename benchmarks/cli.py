"""실험을 띄웁니다.

`python -m benchmarks` 로 부릅니다. `pyproject` 의 script 로 등록하지 않습니다 — 등록하려면
이 패키지를 wheel 에 넣어야 하고, 그러면 제품 이미지에 실험 코드가 들어갑니다.
"""

import argparse
import asyncio
import os
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import yaml

from benchmarks.budget.ledger import Ledger
from benchmarks.budget.meter import Budget
from benchmarks.budget.pricing import SNAPSHOT, UnknownModelError, load_pricing
from benchmarks.cassette.store import Mode
from benchmarks.experiment.definition import load_experiment
from benchmarks.experiment.execute import run_experiment
from benchmarks.experiment.preflight import NotReadyError, PaidRun, Workspace
from benchmarks.grading.client import DEFAULT_JUDGE_MODEL
from benchmarks.grading.run import GradingOutcome, grade_experiment
from benchmarks.grading.verification import verify_judge
from benchmarks.report.compare import ReportError, compare
from benchmarks.report.render import render_markdown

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
    run.add_argument(
        "--paid", action="store_true", help="게이트웨이로 나가 과금되는 실행을 승인합니다"
    )
    run.add_argument(
        "--pricing", type=Path, default=SNAPSHOT, help="유료 실행이 쓸 단가 스냅숏입니다"
    )
    run.add_argument(
        "--ledger", type=Path, default=_default_ledger(), help="유료 호출을 적는 원장입니다"
    )
    _add_workspace(run)
    run.set_defaults(handler=_run)

    grade = commands.add_parser("grade", help="실행 폴더 하나를 판정자로 채점합니다. 과금됩니다")
    grade.add_argument("folder", type=Path)
    grade.add_argument("--paid", action="store_true", help="판정자 호출의 과금을 승인합니다")
    grade.add_argument("--max-usd", type=Decimal, required=True, help="채점이 쓸 수 있는 추정 USD")
    grade.add_argument("--judge-model", default=DEFAULT_JUDGE_MODEL)
    grade.add_argument("--pricing", type=Path, default=SNAPSHOT)
    grade.add_argument("--ledger", type=Path, default=_default_ledger())
    grade.add_argument("--datasets", type=Path, default=Path("datasets"))
    grade.set_defaults(handler=_grade)

    verify = commands.add_parser(
        "verify-judge", help="채점한 실행 폴더로 판정자를 검증합니다. 과금됩니다"
    )
    verify.add_argument("folder", type=Path)
    verify.add_argument("--paid", action="store_true", help="판정자 호출의 과금을 승인합니다")
    verify.add_argument("--max-usd", type=Decimal, required=True, help="검증이 쓸 수 있는 추정 USD")
    verify.add_argument("--judge-model", default=DEFAULT_JUDGE_MODEL)
    verify.add_argument("--anchors", type=Path, default=None, help="등급을 아는 산출의 jsonl")
    verify.add_argument("--pricing", type=Path, default=SNAPSHOT)
    verify.add_argument("--ledger", type=Path, default=_default_ledger())
    verify.add_argument("--datasets", type=Path, default=Path("datasets"))
    verify.set_defaults(handler=_verify)

    report = commands.add_parser(
        "report", help="실행 폴더 둘로 비교 보고서를 씁니다. 모델을 부르지 않습니다"
    )
    report.add_argument("baseline", type=Path)
    report.add_argument("candidate", type=Path)
    report.add_argument("--datasets", type=Path, default=Path("datasets"))
    report.add_argument(
        "--notes", type=Path, default=None, help="주의 구간 지표마다 원인을 적은 yaml"
    )
    report.set_defaults(handler=_report)

    args = parser.parse_args(argv)
    handler: Callable[[argparse.Namespace], int] = args.handler
    return handler(args)


def _judge_budget(args: argparse.Namespace) -> Budget | None:
    """판정자 호출의 과금 조건입니다. 승인이 없거나 단가표에 판정자 모델이 없으면 해당 없음입니다."""
    if not args.paid:
        print("판정자를 불러 과금됩니다. --paid 로 승인해야 뜹니다")
        return None
    pricing = load_pricing(args.pricing)
    try:
        pricing.require_rate(args.judge_model)
    except UnknownModelError as error:
        print(error)
        return None
    return Budget(args.max_usd, pricing, Ledger(args.ledger))


def _verify(args: argparse.Namespace) -> int:
    budget = _judge_budget(args)
    if budget is None:
        return 2
    try:
        result = asyncio.run(
            verify_judge(
                args.folder,
                args.datasets,
                judge_model=args.judge_model,
                budget=budget,
                anchors=args.anchors,
            )
        )
    except ValueError as error:
        print(error)
        return 2
    print(
        f"잡음 바닥 {result.noise_floor} · 앵커 {len(result.anchors)} · 주입 {len(result.injections)}"
    )
    if result.stopped_by:
        print(f"멈춤: {result.stopped_by}")
    print("검증됨" if result.is_verified else "미검증")
    return 0 if result.is_verified else 1


def _grade(args: argparse.Namespace) -> int:
    budget = _judge_budget(args)
    if budget is None:
        return 2
    try:
        outcome = asyncio.run(
            grade_experiment(
                args.folder, args.datasets, judge_model=args.judge_model, budget=budget
            )
        )
    except ValueError as error:
        print(error)
        return 2
    print(f"판정 {outcome.graded} · 결측 {outcome.missing}")
    if outcome.stopped_by:
        print(f"멈춤: {outcome.stopped_by}")
    elif not outcome.graded:
        print("판정한 단위가 없습니다. 판정 대상이 없거나 grades.jsonl 에 결측만 있습니다")
    return _grade_exit_code(outcome)


def _grade_exit_code(outcome: GradingOutcome) -> int:
    """멈췄거나 판정한 단위가 하나도 없으면 1 입니다. 결측이 일부면 채점은 된 것이라 0 입니다."""
    return 1 if outcome.stopped_by or not outcome.graded else 0


def _report(args: argparse.Namespace) -> int:
    target = args.candidate / f"report-{args.baseline.name}.md"
    # 이번에 못 만들면 앞 보고서가 지금 폴더를 설명하는 것처럼 남지 않게 먼저 지웁니다.
    target.unlink(missing_ok=True)
    notes = yaml.safe_load(args.notes.read_text(encoding="utf-8")) if args.notes else {}
    try:
        built = compare(
            args.baseline,
            args.candidate,
            args.datasets,
            notes=notes or {},
        )
    except ReportError as error:
        print(error)
        return 2
    target.write_text(render_markdown(built), encoding="utf-8")
    print(target)
    if built.uninterpreted:
        print(f"미해석: {', '.join(built.uninterpreted)}")
    return 0


def _default_ledger() -> Path:
    """기계 하나에 하나인 원장 자리입니다. worktree 를 새로 파도 누적이 이어지게 레포 밖에 둡니다."""
    data = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(data) / "heymoa" / "benchmarks" / "ledger.jsonl"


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
        repo=args.repo,
        datasets=args.datasets,
        cassettes=args.cassettes,
        results=args.results,
        paid=PaidRun(pricing=args.pricing, ledger=args.ledger) if args.paid else None,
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
    if outcome.record.stopped_by:
        print(f"멈춤: {outcome.record.stopped_by}")
    return 0 if outcome.record.ok else 1
