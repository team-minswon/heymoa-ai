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
from benchmarks.grading.claims.sampling import ClaimSampling
from benchmarks.grading.execution.context import load_graded
from benchmarks.grading.grades import RuleCheckLog
from benchmarks.grading.run import GradingOutcome, grade_folder
from benchmarks.grading.seats import load_rule_layer, record_rule_checks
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
    claims = parser.add_mutually_exclusive_group()
    claims.add_argument(
        "--grades-only",
        action="store_true",
        help="주장 판정을 건너뛰고 등급만 채점합니다. 건너뛴 케이스는 결측이 아니라 건너뜀으로 남습니다",
    )
    claims.add_argument(
        "--claims-sample",
        type=int,
        default=None,
        metavar="N",
        help="주장 판정을 케이스 N 개 표본으로만 합니다. 케이스 id 를 정렬한 뒤 --claims-seed 로 뽑습니다",
    )
    parser.add_argument("--claims-seed", type=int, default=0, help="주장 판정 표본의 시드입니다")
    parser.set_defaults(handler=grade)


def grade(args: argparse.Namespace, settings: BenchmarkSettings, archive: ResultArchive) -> int:
    try:
        settings = with_judge_model(args, settings)
        if args.replay and is_gateway_free(settings):
            raise ValueError(
                "Codex 판정자는 녹음을 지나지 않아 --replay 로 다시 채점할 수 없습니다. "
                "--judge-source gateway 로 녹음을 재생하거나 --replay 를 빼고 Codex 로 다시 채점합니다"
            )
        sampling = _claim_sampling(args)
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
                claim_sampling=sampling,
            )
        )
    except (OSError, ValueError, yaml.YAMLError, StorageError) as error:
        print(error)
        return 2
    claims = outcome.claims
    print(
        f"판정 {outcome.graded} · 결측 {outcome.missing} · "
        f"주장 판정 {claims.judged} · 주장 결측 {claims.missing} · "
        f"주장 건너뛴 케이스 {claims.skipped_cases}"
    )
    if (units := outcome.units) is not None:
        print(f"정답 대조 {units.gold_version} · 회의 {units.meetings} · 판정 빠짐 {units.missing}")
    if (understood := outcome.understanding) is not None:
        print(f"핵심 이해 회의 {understood.meetings} · 판정 빠짐 {understood.missing}")
    if outcome.stopped_by:
        print(f"멈춤: {outcome.stopped_by}")
    elif not outcome.graded:
        print("판정한 단위가 없습니다. 판정 대상이 없거나 grades.jsonl 에 결측만 있습니다")
    return upload_judged(archive, args, settings, grade_exit_code(outcome))


def add_rules(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("folder", type=Path)
    parser.add_argument("--datasets", type=Path, default=None)
    parser.set_defaults(handler=rules)


def rules(args: argparse.Namespace, settings: BenchmarkSettings, archive: ResultArchive) -> int:
    """규칙 층만 다시 돌려 `rule-checks.jsonl` 을 새로 씁니다. 판정자를 부르지 않고 등급·주장은 그대로 둡니다."""
    try:
        graded = load_graded(
            args.folder, args.datasets or settings.paths.datasets, settings.grading
        )
        experiment = graded.experiment
        layer = load_rule_layer(
            experiment.workflow,
            experiment.dataset,
            args.datasets or settings.paths.datasets,
            experiment.language,
        )
        receipt = record_rule_checks(layer, graded.rows, graded.cases, RuleCheckLog(args.folder))
    except (OSError, ValueError, yaml.YAMLError) as error:
        print(error)
        return 2
    print(f"규칙 판정 {len(receipt.records)}줄")
    return 0


def _claim_sampling(args: argparse.Namespace) -> ClaimSampling:
    cases = 0 if args.grades_only else args.claims_sample
    return ClaimSampling(cases=cases, seed=args.claims_seed)


def _grading_calls(args: argparse.Namespace, settings: BenchmarkSettings) -> ModelCalls:
    if args.replay:
        return ReplayedCalls()
    if is_gateway_free(settings):
        return GatewayFreeCalls()
    return RecordedCalls(httpx.AsyncHTTPTransport)


def grade_exit_code(outcome: GradingOutcome) -> int:
    return 1 if outcome.stopped_by or not outcome.graded else 0
