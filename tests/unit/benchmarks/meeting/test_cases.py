from pathlib import Path

import pytest

from benchmarks.meeting.cases import load_cases, to_meeting_input
from tests.paths import DATASETS

DATASETS_WITH_EXPECT = ("synthetic-meeting-proposal-cases-22", "synthetic-meeting-edge-cases-27")
FOLDERS = tuple(DATASETS / "samples" / name for name in DATASETS_WITH_EXPECT)


@pytest.mark.parametrize("folder", FOLDERS, ids=DATASETS_WITH_EXPECT)
def test_케이스_파일마다_회의_분석_입력을_만든다(folder: Path) -> None:
    assert len(load_cases(folder)) == len(tuple(folder.glob("*.json")))


@pytest.mark.parametrize("folder", FOLDERS, ids=DATASETS_WITH_EXPECT)
def test_기대값_폴더가_있으면_케이스마다_기대값을_읽는다(folder: Path) -> None:
    assert all(case.expectation is not None for case in load_cases(folder).values())


def test_발화_시각은_순번으로_채운다() -> None:
    case = load_cases(FOLDERS[0])["01-deploy-execution"]
    assert [u.started_at_ms for u in case.inputs.utterances] == [1000, 2000, 3000, 4000, 5000]


def test_기대값이_없는_폴더는_기대값_없이_읽는다(tmp_path: Path) -> None:
    source = FOLDERS[0] / "01-deploy-execution.json"
    (tmp_path / source.name).write_bytes(source.read_bytes())
    assert load_cases(tmp_path)["01-deploy-execution"].expectation is None


def test_화자를_모르는_발화는_화자_목록에_넣지_않는다() -> None:
    raw = {
        "utterances": [
            {"id": "0000000000001", "sequence": 1, "speaker": None, "text": "배포합니다."}
        ],
        "proposals": [],
    }
    assert to_meeting_input(raw).speakers == ()
