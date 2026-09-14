"""비교 보고서 명령입니다."""

import argparse
from pathlib import Path

import yaml

from benchmarks.experiment.definition import load_experiment
from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.report.comparison.baseline import fetch_baseline
from benchmarks.report.comparison.compare import ReportError, compare
from benchmarks.report.comparison.markdown import render_markdown
from benchmarks.settings import BenchmarkSettings
from benchmarks.storage.archive import ResultArchive
from benchmarks.storage.errors import StorageError


def add_report(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "folders",
        type=Path,
        nargs="+",
        metavar="folder",
        help="[기준선 폴더] 후보 폴더. 후보만 주면 후보 정의가 가리킨 기준선 결과를 찾거나 받습니다",
    )
    parser.add_argument("--datasets", type=Path, default=None)
    parser.add_argument(
        "--results", type=Path, default=None, help="가리킨 기준선 결과를 찾고 받을 자리입니다"
    )
    parser.add_argument(
        "--notes", type=Path, default=None, help="주의 구간 지표마다 원인을 적은 yaml"
    )
    parser.set_defaults(handler=report)


def report(args: argparse.Namespace, settings: BenchmarkSettings, archive: ResultArchive) -> int:
    try:
        notes = yaml.safe_load(args.notes.read_text(encoding="utf-8")) if args.notes else {}
        baseline, candidate = _report_folders(args, settings, archive)
        target = ExperimentFolder(candidate).report(baseline.name)
        # 실패한 새 비교를 앞 보고서가 설명하는 것처럼 보이지 않게 합니다.
        target.unlink(missing_ok=True)
        built = compare(
            baseline,
            candidate,
            args.datasets or settings.paths.datasets,
            notes=notes or {},
            minimum_samples=settings.experiment.minimum_samples,
        )
    except (OSError, ValueError, yaml.YAMLError, ReportError, StorageError) as error:
        print(error)
        return 2
    target.write_text(render_markdown(built), encoding="utf-8")
    print(target)
    if built.uninterpreted_measures:
        print(f"미해석: {', '.join(built.uninterpreted_measures)}")
    return 0


def _report_folders(
    args: argparse.Namespace, settings: BenchmarkSettings, archive: ResultArchive
) -> tuple[Path, Path]:
    if len(args.folders) > 2:
        raise ReportError("폴더는 기준선과 후보 둘까지 받습니다")
    if len(args.folders) == 2:
        return args.folders[0], args.folders[1]
    candidate = args.folders[0]
    reference = load_experiment(ExperimentFolder(candidate).definition).baseline
    if reference is None:
        raise ReportError("후보 정의가 기준선 결과를 가리키지 않습니다. 기준선 폴더를 같이 주세요")
    results = args.results or settings.paths.results
    return fetch_baseline(reference, results, archive), candidate
