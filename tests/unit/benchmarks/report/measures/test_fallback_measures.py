"""회의 요약 기록의 `agenda` 에서 대체 발생을 채점 없이 세는가. 셀 수 없는 줄은 0 으로 세지 않는가."""

from pathlib import Path
from typing import Any

from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.report.measures.folder import measure_folder
from benchmarks.report.measures.structure import fallback_measures
from tests.paths import DATASETS
from tests.unit.benchmarks.report.folders import make_folder

_SUMMARY = {"SUMMARY": {"result": {"headline": "h", "decisions": [], "sections": []}}}


def _agenda(
    segmentation: str | None = None,
    readings: tuple[str | None, ...] = (),
    overview: str | None = None,
    dropped: int = 0,
) -> dict[str, Any]:
    return {
        "segmentation": segmentation,
        "readings": list(readings),
        "overview": overview,
        "dropped_readings": dropped,
    }


def _folder(tmp_path: Path, *rows: dict[str, Any]) -> ExperimentFolder:
    directory = ExperimentFolder(make_folder(tmp_path, "e1", workflow="meeting_summary"))
    for n, row in enumerate(rows):
        directory.append({"condition": "baseline", "case_id": f"m{n}", "ok": True} | row)
    return directory


def _value(directory: ExperimentFolder, name: str) -> Any:
    return next(m for m in fallback_measures(directory) if m.name == name)


def test_fallback_세_단계의_대체를_모두_센다(tmp_path: Path) -> None:
    agenda = _agenda(
        "GENERATION_TIMEOUT", (None, "INVALID_OUTPUT", "GENERATION_FAILED"), "INVALID_OUTPUT"
    )
    directory = _folder(tmp_path, {"regions": _SUMMARY, "agenda": agenda})
    assert _value(directory, "대체 발생 수").value == 4


def test_fallback_대체가_없으면_0_이다(tmp_path: Path) -> None:
    directory = _folder(tmp_path, {"regions": _SUMMARY, "agenda": _agenda(readings=(None, None))})
    assert _value(directory, "대체 발생 수").value == 0


def test_fallback_버린_해석_항목은_따로_센다(tmp_path: Path) -> None:
    directory = _folder(
        tmp_path,
        {"regions": _SUMMARY, "agenda": _agenda(dropped=2)},
        {"regions": _SUMMARY, "agenda": _agenda(dropped=1)},
    )
    assert (
        _value(directory, "버린 해석 항목 수").value,
        _value(directory, "대체 발생 수").value,
    ) == (
        3,
        0,
    )


def test_fallback_요약은_성공했는데_agenda_가_없으면_값을_비운다(tmp_path: Path) -> None:
    directory = _folder(
        tmp_path,
        {"regions": _SUMMARY, "agenda": _agenda()},
        {"regions": _SUMMARY},
    )
    measure = _value(directory, "대체 발생 수")
    assert (measure.value, measure.missing) == (None, 1)


def test_fallback_요약이_실패한_줄은_대체가_아니라_실패율로_센다(tmp_path: Path) -> None:
    failed = {"SUMMARY": {"failure": {"code": "GENERATION_FAILED"}}}
    directory = _folder(tmp_path, {"ok": False, "regions": failed})
    measure = _value(directory, "대체 발생 수")
    assert (measure.value, measure.valid, measure.missing) == (None, 0, 0)


def test_fallback_회의_요약_폴더의_지표에_실린다(tmp_path: Path) -> None:
    directory = _folder(
        tmp_path, {"regions": _SUMMARY, "agenda": _agenda(overview="INVALID_OUTPUT")}
    )
    measures = {m.name: m.value for m in measure_folder(directory.folder, DATASETS).measures}
    assert measures["대체 발생 수"] == 1


def test_fallback_회의_요약이_아닌_폴더에는_행이_없다(tmp_path: Path) -> None:
    folder = make_folder(tmp_path, "e1", grades=(5,))
    names = {m.name for m in measure_folder(folder, DATASETS).measures}
    assert "대체 발생 수" not in names
