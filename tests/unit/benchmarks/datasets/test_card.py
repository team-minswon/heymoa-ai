from pathlib import Path

import pytest
from benchmarks.datasets.card import CardNotFoundError, Format, Visibility, load_card

ROOT = Path(__file__).resolve().parents[4] / "datasets"


def test_합성_데이터셋_카드를_읽는다() -> None:
    assert load_card("synthetic-meetings-2", root=ROOT).unit == "session"


def test_합성_데이터셋은_본문까지_공개한다() -> None:
    assert load_card("synthetic-meetings-2", root=ROOT).visibility is Visibility.FULL


def test_샘플만_있는_데이터셋의_형식은_json이다() -> None:
    assert load_card("synthetic-meetings-2", root=ROOT).format is Format.JSON


def test_없는_카드는_실패한다() -> None:
    with pytest.raises(CardNotFoundError):
        load_card("없는-데이터셋", root=ROOT)
