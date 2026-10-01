"""실행 결과 채점 명령입니다."""

import argparse
import asyncio
from pathlib import Path

import httpx
import yaml

from benchmarks.cassette.calls import GatewayFreeCalls, ModelCalls, RecordedCalls, ReplayedCalls
from benchmarks.commands.judging import (
    add_judge_options,
    build_judge_budget,
    is_gateway_free,
    upload_judged,
    with_judge_model,
)
from benchmarks.grading.run import GradingOutcome, grade_folder
from benchmarks.settings import BenchmarkSettings
from benchmarks.storage.archive import ResultArchive
from benchmarks.storage.commands import confirm_remote_access
from benchmarks.storage.errors import StorageError


def add_grade(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("folder", type=Path)
    add_judge_options(parser)
    parser.add_argument(
        "--replay",
        action="store_true",
        help="폴더에 녹음한 판정자 응답으로 과금 없이 다시 채점합니다. --paid·--max-usd 가 필요 없습니다",
    )
    parser.set_defaults(handler=grade)


def grade(args: argparse.Namespace, settings: BenchmarkSettings, archive: ResultArchive) -> int:
    try:
        settings = with_judge_model(args, settings)
        unbilled = args.replay or is_gateway_free(settings)
        budget = None if unbilled else build_judge_budget(args, settings)
    except (OSError, ValueError, yaml.YAMLError) as error:
        print(error)
        return 2
    if budget is None and not unbilled:
        return 2
    if not args.replay and not confirm_remote_access(archive):
        return 2
    try:
        outcome = asyncio.run(
            grade_folder(
                args.folder,
                args.datasets or settings.paths.datasets,
                settings=settings,
                budget=budget,
                calls=_grading_calls(args, settings),
                archive=archive,
            )
        )
    except (OSError, ValueError, yaml.YAMLError, StorageError) as error:
        print(error)
        return 2
    claims = outcome.claims
    print(
        f"판정 {outcome.graded} · 결측 {outcome.missing} · "
        f"주장 판정 {claims.judged} · 주장 결측 {claims.missing}"
    )
    if outcome.stopped_by:
        print(f"멈춤: {outcome.stopped_by}")
    elif not outcome.graded:
        print("판정한 단위가 없습니다. 판정 대상이 없거나 grades.jsonl 에 결측만 있습니다")
    return upload_judged(archive, args, settings, grade_exit_code(outcome))


def _grading_calls(args: argparse.Namespace, settings: BenchmarkSettings) -> ModelCalls:
    if args.replay:
        return ReplayedCalls()
    if is_gateway_free(settings):
        return GatewayFreeCalls()
    return RecordedCalls(httpx.AsyncHTTPTransport)


def grade_exit_code(outcome: GradingOutcome) -> int:
    return 1 if outcome.stopped_by or not outcome.graded else 0
