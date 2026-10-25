import json
from pathlib import Path
from typing import Any

from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.report.measures.folder import measure_folder
from benchmarks.report.measures.quality import understanding_measures
from tests.paths import DATASETS
from tests.unit.benchmarks.report.folders import make_folder


def _answer(meeting: int, agendas: tuple[int, ...]) -> dict[str, Any]:
    return {
        "meeting": {"grade": meeting, "core": "c", "obscured": False, "reason": "r"},
        "agendas": [{"agenda": f"A{n}", "grade": g} for n, g in enumerate(agendas, 1)],
    }


def _folder(tmp_path: Path, *lines: dict[str, Any]) -> ExperimentFolder:
    directory = ExperimentFolder(tmp_path)
    directory.understanding.write_text(
        "".join(json.dumps({"case_id": f"m{n}"} | line) + "\n" for n, line in enumerate(lines)),
        encoding="utf-8",
    )
    return directory


def _values(directory: ExperimentFolder) -> dict[str, float | None]:
    return {m.name: m.value for m in understanding_measures(directory)}


def test_계열마다_회의_등급_평균을_낸다(tmp_path: Path) -> None:
    directory = _folder(
        tmp_path,
        {"sol": _answer(4, (5,)), "sonnet": _answer(3, (4,)), "missing": 0},
        {"sol": _answer(2, (3,)), "sonnet": _answer(5, (4,)), "missing": 0},
    )
    assert (
        _values(directory)["핵심 이해(회의) sol"],
        _values(directory)["핵심 이해(회의) sonnet"],
    ) == (
        3.0,
        4.0,
    )


def test_안건_등급은_회의를_가리지_않고_안건마다_평균한다(tmp_path: Path) -> None:
    directory = _folder(
        tmp_path,
        {"sol": _answer(4, (5, 3)), "sonnet": _answer(4, ()), "missing": 0},
        {"sol": _answer(4, (1,)), "sonnet": _answer(4, ()), "missing": 0},
    )
    assert _values(directory)["핵심 이해(안건) sol"] == 3.0


def test_판정_빠짐이_있으면_값을_비운다(tmp_path: Path) -> None:
    directory = _folder(
        tmp_path,
        {"sol": _answer(4, (5,)), "sonnet": {"meeting": None, "agendas": None}, "missing": 2},
    )
    assert set(_values(directory).values()) == {None}


def test_물음을_못_만든_회의도_빠짐으로_값을_비운다(tmp_path: Path) -> None:
    directory = _folder(tmp_path, {"error": "KeyError", "missing": 4})
    assert set(_values(directory).values()) == {None}


def test_판정하지_않은_폴더는_행을_세우지_않는다(tmp_path: Path) -> None:
    assert understanding_measures(ExperimentFolder(tmp_path)) == ()


def test_폴더_지표에_핵심_이해가_실린다(tmp_path: Path) -> None:
    folder = make_folder(tmp_path, "e1", grades=(5,))
    _folder(folder, {"sol": _answer(4, (5,)), "sonnet": _answer(3, (4,)), "missing": 0})
    names = {m.name for m in measure_folder(folder, DATASETS).measures}
    assert "핵심 이해(안건) sonnet" in names
