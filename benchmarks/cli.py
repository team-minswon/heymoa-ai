"""실험 명령을 등록합니다.

`python -m benchmarks` 로 부릅니다. `pyproject` 의 script 로 등록하지 않습니다 — 등록하려면
이 패키지를 wheel 에 넣어야 하고, 그러면 제품 이미지에 실험 코드가 들어갑니다.
"""

import argparse
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

from benchmarks.commands.gold import add_gold
from benchmarks.commands.grade import add_grade, add_rules
from benchmarks.commands.index import add_index
from benchmarks.commands.paired import add_judge_agreement, add_paired
from benchmarks.commands.publish import add_publish
from benchmarks.commands.report import add_report
from benchmarks.commands.run import add_run
from benchmarks.commands.translate import add_translate
from benchmarks.commands.verify import add_verify
from benchmarks.settings import DEFAULT_SETTINGS, BenchmarkEnv, BenchmarkSettings, load_settings
from benchmarks.storage.archive import ClientFactory, ResultArchive
from benchmarks.storage.commands import add_storage
from benchmarks.storage.layout import StorageLayout
from benchmarks.storage.session import open_clients

type Handler = Callable[[argparse.Namespace, BenchmarkSettings, ResultArchive], int]


def main(
    argv: list[str] | None = None,
    *,
    env: BenchmarkEnv | None = None,
    connect: ClientFactory = open_clients,
) -> int:
    """명령의 종료 코드를 돌려줍니다.

    2 는 명령이 안 뜬 상태, 1 은 실행·채점·검증 실패, 3 은 로컬 결과를 냈지만 원격 보관 실패입니다.
    """
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        settings = load_settings(args.settings)
    except (OSError, ValueError, yaml.YAMLError) as error:
        print(f"설정을 읽지 못했습니다: {args.settings}\n{error}")
        return 2
    handler: Handler = args.handler
    archive = ResultArchive(env or BenchmarkEnv(), StorageLayout(settings.storage), connect)
    return handler(args, settings, archive)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="benchmarks", description=__doc__)
    parser.add_argument(
        "--settings",
        type=Path,
        default=DEFAULT_SETTINGS,
        help="조정 값 yml 입니다. 명시한 플래그가 이 값을 덮습니다",
    )
    _register_commands(parser.add_subparsers(dest="command", required=True))
    return parser


def _register_commands(commands: Any) -> None:
    add_run(commands.add_parser("run", help="실험 하나를 띄웁니다"))
    add_index(
        commands.add_parser(
            "index", help="채팅 실험의 실물 색인을 임베딩만 불러 채웁니다. 녹음이면 과금됩니다"
        )
    )
    add_grade(commands.add_parser("grade", help="실행 폴더 하나를 판정자로 채점합니다. 과금됩니다"))
    add_rules(
        commands.add_parser(
            "rules", help="실행 폴더의 규칙 층만 다시 판정합니다. 판정자를 부르지 않습니다"
        )
    )
    add_verify(
        commands.add_parser(
            "verify-judge", help="채점한 실행 폴더로 판정자를 검증합니다. 과금됩니다"
        )
    )
    add_report(
        commands.add_parser(
            "report",
            help="실행 폴더 둘, 또는 기준선 결과를 가리킨 후보 폴더 하나로 비교 보고서를 씁니다. "
            "모델을 부르지 않습니다",
        )
    )
    add_paired(
        commands.add_parser(
            "paired",
            help="기준선·조건 회차 여럿을 케이스·턴으로 맞대어 부호 검정·McNemar·턴 구조를 냅니다. "
            "모델을 부르지 않습니다",
        )
    )
    add_judge_agreement(
        commands.add_parser(
            "judge-agreement",
            help="같은 기록을 두 계열 판정자로 채점한 두 폴더의 일치를 냅니다. 모델을 부르지 않습니다",
        )
    )
    add_storage(commands.add_parser("storage", help="결과를 결과 버킷에 보관하고 받습니다"))
    add_translate(
        commands.add_parser(
            "translate",
            help="샘플 데이터셋을 영어 번역 셋으로 씁니다. 구독 경로라 과금되지 않습니다",
        )
    )
    add_gold(
        commands.add_parser(
            "gold", help="두 계열의 내용 단위 정답 데이터셋을 씁니다. 구독 경로라 과금되지 않습니다"
        )
    )
    add_publish(
        commands.add_parser(
            "publish", help="결과 폴더를 모아 연구 보고서를 발행합니다. 모델을 부르지 않습니다"
        )
    )
