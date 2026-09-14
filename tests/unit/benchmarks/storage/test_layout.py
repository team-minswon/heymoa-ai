"""결과 버킷의 키 배치입니다. lane 별로 쌓이고, 바깥에서 온 이름이 접두사를 벗어나지 못합니다."""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from benchmarks.settings import StorageSettings
from benchmarks.storage.errors import InvalidKeyError
from benchmarks.storage.layout import StorageLayout, object_key, relative_path

LAYOUT = StorageLayout(StorageSettings(lanes="lanes", cassettes="cassettes", datasets="datasets"))
AT = datetime(2026, 9, 14, 1, 2, 3, tzinfo=UTC)
UNSAFE = ["", ".", "..", "a/b", "/abs", "a\\b", "a\x00b"]


def test_실행_폴더는_lane_아래_runs에_둔다() -> None:
    assert LAYOUT.run_prefix("live", "e001-smoke") == "lanes/live/runs/e001-smoke/"


def test_색인은_lane_아래_시각순_이름으로_둔다() -> None:
    assert (
        LAYOUT.index_key("live", "e001-smoke", AT)
        == "lanes/live/index/20260914T010203Z-e001-smoke.json"
    )


def test_색인_시각은_UTC로_맞춘다() -> None:
    kst = AT.astimezone(timezone(timedelta(hours=9)))

    assert LAYOUT.index_key("live", "e001", kst) == LAYOUT.index_key("live", "e001", AT)


def test_시각대_없는_시각은_거절한다() -> None:
    with pytest.raises(InvalidKeyError):
        LAYOUT.index_key("live", "e001", datetime(2026, 9, 14))  # noqa: DTZ001


def test_데이터셋은_지문_아래에_둔다() -> None:
    assert LAYOUT.dataset_prefix("ami-meetings-171", "ab12") == "datasets/ami-meetings-171/ab12/"


def test_카세트는_lane_사이에서_나눠_쓴다() -> None:
    assert LAYOUT.cassette_key("ff00.json") == "cassettes/ff00.json"


def test_설정의_접두사를_쓴다() -> None:
    layout = StorageLayout(StorageSettings(lanes="l", cassettes="c", datasets="d"))

    assert layout.run_prefix("live", "e001") == "l/live/runs/e001/"


@pytest.mark.parametrize("name", UNSAFE)
def test_실행_이름의_경로_조작을_거절한다(name: str) -> None:
    with pytest.raises(InvalidKeyError):
        LAYOUT.run_prefix("live", name)


@pytest.mark.parametrize("name", UNSAFE)
def test_lane_이름의_경로_조작을_거절한다(name: str) -> None:
    with pytest.raises(InvalidKeyError):
        LAYOUT.run_prefix(name, "e001")


@pytest.mark.parametrize("relative", ["../x", "/etc/passwd", "a//b", "a/./b", ""])
def test_올릴_파일의_상대_경로_조작을_거절한다(relative: str) -> None:
    with pytest.raises(InvalidKeyError):
        object_key("lanes/live/runs/e001/", relative)


def test_받을_키가_접두사를_벗어나면_거절한다() -> None:
    with pytest.raises(InvalidKeyError):
        relative_path("lanes/live/runs/e001/", "lanes/live/runs/e001/../../other/x")


def test_다른_접두사의_키는_거절한다() -> None:
    with pytest.raises(InvalidKeyError):
        relative_path("lanes/live/runs/e001/", "lanes/live/runs/e0010/x")


def test_받을_키의_상대_경로를_돌려준다() -> None:
    assert (
        relative_path("lanes/live/runs/e001/", "lanes/live/runs/e001/a/b.json").as_posix()
        == "a/b.json"
    )
