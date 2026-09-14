"""연구 보고서 발행 명령입니다."""

import argparse
from pathlib import Path

import yaml

from benchmarks.report.publication.contents import Sources
from benchmarks.report.publication.markdown.document import render_publication
from benchmarks.report.publication.reading import build_publication
from benchmarks.report.publication.writing import write_publication
from benchmarks.settings import BenchmarkSettings
from benchmarks.storage.archive import ResultArchive


def add_publish(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--baseline", type=Path, default=None, help="나란히 놓을 기준선 결과 폴더")
    parser.add_argument(
        "--verification", type=Path, default=None, help="판정자를 검증한 결과 폴더. 비면 후보 폴더"
    )
    parser.add_argument("--datasets", type=Path, default=None)
    parser.add_argument("--reports", type=Path, default=None)
    parser.add_argument(
        "--notes",
        type=Path,
        default=None,
        help="주의 구간 지표마다 원인을 적은 yaml. 모델 초안은 {note, drafted_by} 로 적습니다",
    )
    parser.set_defaults(handler=publish)


def publish(args: argparse.Namespace, settings: BenchmarkSettings, _archive: ResultArchive) -> int:
    try:
        notes = yaml.safe_load(args.notes.read_text(encoding="utf-8")) if args.notes else {}
        sources = Sources(args.candidate, args.baseline, args.verification)
        built = build_publication(
            sources,
            datasets=args.datasets or settings.paths.datasets,
            notes=notes or {},
            settings=settings,
        )
    except (OSError, ValueError, yaml.YAMLError) as error:
        print(error)
        return 2
    print(
        write_publication(built, render_publication(built), args.reports or settings.paths.reports)
    )
    if built.uninterpreted_measures:
        print(f"미해석: {', '.join(built.uninterpreted_measures)}")
    return 0
