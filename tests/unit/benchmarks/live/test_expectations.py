"""실시간 데이터셋의 기대값 파일이 전부 대조 모양으로 읽히는지 봅니다."""

from pathlib import Path

import pytest

from benchmarks.live.expectations import load_expectation, load_expectations
from tests.paths import DATASETS
from tests.unit.benchmarks.live.scripted import LIVE_DATASET, LIVE_SESSIONS

FOLDER = DATASETS / "samples" / LIVE_DATASET / "expect"


@pytest.mark.parametrize("path", sorted(FOLDER.glob("*.json")), ids=lambda path: path.stem)
def test_기대값_파일이_읽힌다(path: Path) -> None:
    assert load_expectation(path).session_id == path.stem


def test_세션마다_기대값이_있다() -> None:
    assert set(load_expectations(FOLDER)) == {session.session_id for session in LIVE_SESSIONS}
