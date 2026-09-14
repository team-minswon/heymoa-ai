"""기준선 결과를 로컬 결과 자리에서 찾고, 없으면 결과 버킷에서 받는지 봅니다. 버킷은 메모리 대역입니다."""

from pathlib import Path

import pytest

from benchmarks.cli import main
from benchmarks.experiment.definition import BaselineReference, Experiment
from benchmarks.experiment.manifest import ExperimentRecord
from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.report.comparison.baseline import fetch_baseline
from benchmarks.settings import BenchmarkEnv, StorageSettings
from benchmarks.storage.archive import ResultArchive
from benchmarks.storage.layout import StorageLayout
from benchmarks.storage.s3 import S3ResultStore
from benchmarks.storage.session import AwsClients
from tests.paths import DATASETS
from tests.unit.benchmarks.report.folders import make_folder
from tests.unit.benchmarks.storage.memory import BUCKET, PROFILE, MemoryS3, MemorySts

_LAYOUT = StorageLayout(StorageSettings(lanes="lanes", cassettes="cassettes", datasets="datasets"))

_RUN = "e001-probe-2026-09-14-analysis"
_REVISION = "c4727bc8" + "0" * 32
_REFERENCE = BaselineReference(lane="analysis", run=_RUN, code_rev=_REVISION[:8])


def _baseline(root: Path) -> Path:
    folder = make_folder(root, _RUN)
    record = ExperimentRecord.read(folder)
    record.code_rev = _REVISION
    record.conditions = {"baseline": {}}
    record.write(folder)
    return folder


def test_로컬에_없는_기준선은_결과_버킷에서_받는다(tmp_path: Path) -> None:
    clients = AwsClients(profile=PROFILE, sts=MemorySts(), s3=MemoryS3())
    S3ResultStore(clients, BUCKET, _LAYOUT).upload_run(
        "analysis", _RUN, _baseline(tmp_path / "elsewhere")
    )
    env = BenchmarkEnv(_env_file=None, aws_profile=PROFILE, results_bucket=BUCKET)
    archive = ResultArchive(env, _LAYOUT, lambda _: clients)

    found = fetch_baseline(_REFERENCE, tmp_path / "results", archive)

    assert ExperimentFolder(found).manifest.is_file()


def test_버킷_설정이_없고_로컬에도_없으면_보고서가_안_뜬다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BENCHMARK_RESULTS_BUCKET", "")
    candidate = _comparison_candidate(tmp_path)
    code = main(
        [
            "report",
            str(candidate),
            "--results",
            str(tmp_path / "results"),
            "--datasets",
            str(DATASETS),
        ]
    )
    assert code == 2


def test_조건이_둘_이상인_결과는_기준선으로_쓰지_않는다(tmp_path: Path) -> None:
    folder = _baseline(tmp_path)
    record = ExperimentRecord.read(folder)
    record.conditions = {"baseline": {}, "candidate": {}}
    record.write(folder)

    with pytest.raises(ValueError, match="조건이 하나가 아닙니다"):
        fetch_baseline(_REFERENCE, tmp_path, None)


def _comparison_candidate(tmp_path: Path) -> Path:
    candidate = make_folder(tmp_path, "e002-probe-2026-09-14-analysis")
    experiment = Experiment.model_validate(
        {
            "name": "probe",
            "kind": "comparison",
            "workflow": "analysis",
            "variable": "prompt",
            "dataset": "synthetic-meetings-2",
            "mode": "record",
            "conditions": [{"name": "candidate"}],
            "baseline": _REFERENCE.model_dump(mode="json"),
            "criteria": {
                "question": "q",
                "metric": "m",
                "unit": "u",
                "decision": "d",
                "n_min": 100,
                "measurable": True,
                "baseline_measured": True,
            },
        }
    )
    ExperimentFolder(candidate).open(experiment)
    return candidate
