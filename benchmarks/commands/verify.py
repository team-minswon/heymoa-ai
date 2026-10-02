"""판정자 검증 명령입니다."""

import argparse
import asyncio
from pathlib import Path

import yaml

from benchmarks.budget.meter import Budget
from benchmarks.budget.pricing import UnknownModelError
from benchmarks.commands.judging import (
    add_judge_options,
    build_judge_budget,
    is_gateway_free,
    upload_judged,
    with_judge_model,
)
from benchmarks.grading.verification.run import verify_judge
from benchmarks.grading.verification.state import Verification, VerificationState
from benchmarks.settings import BenchmarkSettings
from benchmarks.storage.archive import ResultArchive
from benchmarks.storage.commands import confirm_remote_access


def add_verify(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("folder", type=Path)
    add_judge_options(parser)
    parser.add_argument(
        "--anchors",
        type=Path,
        default=None,
        help="등급을 아는 산출의 jsonl. 비우면 두 계열 주석 모델이 앵커를 확정해 폴더의 anchors.jsonl 에 남깁니다",
    )
    parser.set_defaults(handler=verify)


def verify(args: argparse.Namespace, settings: BenchmarkSettings, archive: ResultArchive) -> int:
    try:
        settings = with_judge_model(args, settings)
        # 앵커를 안 주면 주석 모델을 게이트웨이로 불러 Codex 판정자여도 과금됩니다.
        unbilled = is_gateway_free(settings) and args.anchors is not None
        budget = None if unbilled else build_judge_budget(args, settings)
    except (OSError, ValueError, yaml.YAMLError) as error:
        print(error)
        return 2
    if not unbilled and (budget is None or not _can_price_annotators(args, settings, budget)):
        return 2
    if not confirm_remote_access(archive):
        return 2
    try:
        result = asyncio.run(
            verify_judge(
                args.folder,
                args.datasets or settings.paths.datasets,
                settings=settings,
                budget=budget,
                anchors=args.anchors,
            )
        )
    except (OSError, ValueError, yaml.YAMLError) as error:
        print(error)
        return 2
    _print_result(result)
    code = 0 if result.state is VerificationState.VERIFIED else 1
    return upload_judged(archive, args, settings, code)


def _print_result(result: Verification) -> None:
    print(
        f"잡음 바닥 {result.noise_floor} · 앵커 {len(result.anchors)} · 주입 {len(result.injections)}"
    )
    if result.agreement is not None:
        agreement = result.agreement
        print(
            f"앵커 주석 {agreement.samples} · 일치 {agreement.exact} · 가중 κ {agreement.weighted_kappa}"
        )
    if result.stopped_by:
        print(f"멈춤: {result.stopped_by}")
    print(result.state.value)
    for failed in result.failed_checks:
        print(f"실패한 검증: {failed.kind} {failed.detail}")


def _can_price_annotators(
    args: argparse.Namespace, settings: BenchmarkSettings, budget: Budget
) -> bool:
    if args.anchors is not None:
        return True
    try:
        for model in settings.annotation.models:
            budget.pricing.require_rate(model)
    except UnknownModelError as error:
        print(error)
        return False
    return True
