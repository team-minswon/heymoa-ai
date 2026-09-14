from benchmarks.datasets.card import load_card
from benchmarks.datasets.references import load_references
from tests.paths import DATASETS


def _ami() -> dict[str, object]:
    references = load_references(load_card("ami-meetings-171", root=DATASETS), root=DATASETS)
    assert references is not None
    return dict(references)


def test_요약이_있는_회의만_참조를_갖는다() -> None:
    assert len(_ami()) == 142


def test_요약이_없는_회의는_빠진다() -> None:
    assert "EN2001a" not in _ami()


def test_절이_우리_섹션_키로_옮겨진다() -> None:
    references = load_references(load_card("ami-meetings-171", root=DATASETS), root=DATASETS)
    assert references is not None
    assert references["ES2002a"].items["action_items"]


def test_참조가_없는_데이터셋은_0건이_아니라_해당_없음이다() -> None:
    card = load_card("synthetic-meetings-2", root=DATASETS)
    assert load_references(card, root=DATASETS) is None
