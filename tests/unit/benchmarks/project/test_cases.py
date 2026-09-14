"""두 프로젝트 데이터셋의 케이스가 전부 제품 입력으로 읽히는지 봅니다."""

import json
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from benchmarks.meeting.cases import to_meeting_input
from benchmarks.project.cases import read_relation_case, read_summary_case
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from tests.paths import DATASETS, ROOT

RELATIONS = tuple(
    sorted((DATASETS / "samples" / "synthetic-meeting-project-relation-cases-26").glob("*.json"))
)
SUMMARIES = tuple(
    sorted((DATASETS / "samples" / "synthetic-project-summary-cases-24").glob("*.json"))
)


@pytest.mark.parametrize("path", RELATIONS, ids=lambda path: path.stem)
def test_관계_케이스를_판정_입력으로_읽는다(path: Path) -> None:
    assert read_relation_case(path).inputs.meeting.note_id == Tsid(1)


@pytest.mark.parametrize("path", SUMMARIES, ids=lambda path: path.stem)
def test_요약_케이스를_프로젝트_입력으로_읽는다(path: Path) -> None:
    assert read_summary_case(path).inputs.project.project_id


def test_관계_데이터셋은_스물여섯_건이다() -> None:
    assert len(RELATIONS) == 26


def test_요약_데이터셋은_스물네_건이다() -> None:
    assert len(SUMMARIES) == 24


def test_관계_케이스의_회의_입력은_회의_자리_로더로_읽는다() -> None:
    raw = json.loads(RELATIONS[0].read_text(encoding="utf-8"))["meeting"]
    assert read_relation_case(RELATIONS[0]).inputs.meeting == to_meeting_input(raw)


def test_현재가_아닌_항목은_후보에서_뺀다() -> None:
    path = RELATIONS[16]  # 17-orbit-stale-price: 후보는 현재 항목 하나뿐입니다
    inputs = read_relation_case(path).inputs
    assert [item.reference.id for item in inputs.targets] == [parse_tsid("000000030FFSS")]


def test_후보가_도착_항목_순서를_정한다() -> None:
    path = RELATIONS[0]
    inputs = read_relation_case(path).inputs
    assert [str(item.reference.id) for item in inputs.targets] == ["000000030AKHR", "000000030AKHS"]


def _copy_case(source: Path, folder: Path, edit: Callable[[dict[str, Any]], None]) -> Path:
    """케이스와 기대 파일을 `folder` 로 옮겨 적고, 기대 파일만 `edit` 로 고칩니다."""
    (folder / "expect").mkdir()
    target = folder / source.name
    shutil.copy(source, target)
    expect = json.loads((source.parent / "expect" / source.name).read_text(encoding="utf-8"))
    edit(expect)
    (folder / "expect" / source.name).write_text(json.dumps(expect), encoding="utf-8")
    return target


def test_관계_기대의_중첩_키_오타는_읽을_때_거절한다(tmp_path: Path) -> None:
    path = _copy_case(
        RELATIONS[0], tmp_path, lambda expect: expect["relations"].update(exact_pair=True)
    )
    with pytest.raises(ValidationError):
        read_relation_case(path)


def test_관계_기대의_모르는_종류는_읽을_때_거절한다(tmp_path: Path) -> None:
    def misspell(expect: dict[str, Any]) -> None:
        expect["relations"]["pairs"][0]["kinds"] = ["REPLACE"]

    path = _copy_case(RELATIONS[0], tmp_path, misspell)
    with pytest.raises(ValidationError):
        read_relation_case(path)


def test_요약_기대의_모르는_키는_읽을_때_거절한다(tmp_path: Path) -> None:
    path = _copy_case(SUMMARIES[0], tmp_path, lambda expect: expect.update(must_covers={}))
    with pytest.raises(ValidationError):
        read_summary_case(path)


_PROBE = (
    "import sys, benchmarks.project.cases; "
    "print(sorted(m for m in ('fastapi', 'heymoa.main') if m in sys.modules))"
)


def test_케이스_로더는_웹_표면과_앱_조립을_싣지_않는다() -> None:
    """import 계약 예외(케이스 로더 → wire 스키마)의 근거입니다. 새 프로세스에서 로더만 import 해 봅니다.

    이 테스트가 깨지면 예외를 둔 이유가 사라진 것이라 `pyproject.toml` 의 `ignore_imports` 도 다시 봅니다.
    """
    probed = subprocess.run(  # noqa: S603
        [str(shutil.which("uv")), "run", "--no-sync", "python", "-c", _PROBE],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    assert probed.stdout.strip().splitlines()[-1] == "[]"
