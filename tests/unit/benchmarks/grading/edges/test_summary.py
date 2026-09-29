from benchmarks.grading.edges.injections import Injection
from benchmarks.grading.edges.summary import tally, validity

SWAP = Injection.SWAP_TARGET


def _pairs(*grades: tuple[int, int]) -> tuple[tuple[Injection, int, int], ...]:
    return tuple((SWAP, original, injected) for original, injected in grades)


def test_맞는_원_간선보다_내려간_비율을_잰다() -> None:
    (row,) = validity(_pairs((5, 1), (4, 4), (5, 2), (4, 1)), min_lower_share=0.7, min_drop=1.0)
    assert row.lower_share == 0.75


def test_맞는_원_간선에서만_잰다() -> None:
    (row,) = validity(_pairs((5, 1), (2, 5)), min_lower_share=0.7, min_drop=1.0)
    assert row.eligible == 1


def test_내려간_폭의_평균을_잰다() -> None:
    (row,) = validity(_pairs((5, 1), (4, 4)), min_lower_share=0.5, min_drop=1.0)
    assert row.mean_drop == 2.0


def test_덜_내려가면_판정자를_못_쓴다() -> None:
    (row,) = validity(_pairs((5, 5), (5, 4), (5, 1)), min_lower_share=0.7, min_drop=1.0)
    assert not row.passed


def test_맞는_원_간선이_없으면_판정자를_못_쓴다() -> None:
    (row,) = validity(_pairs((2, 1)), min_lower_share=0.7, min_drop=1.0)
    assert not row.passed


def test_채택_간선을_맞음_틀림_경계로_센다() -> None:
    counts = tally(("a", "b", "c", "d", "e"), {"a": 5, "b": 4, "c": 3, "d": 1})
    assert (counts.correct, counts.wrong, counts.boundary, counts.missing) == (2, 1, 1, 1)


def test_정밀도는_판정된_간선_가운데_맞음의_비율이다() -> None:
    assert tally(("a", "b", "c", "d", "e"), {"a": 5, "b": 4, "c": 3, "d": 1}).precision == 0.5


def test_판정된_간선이_없으면_정밀도가_없다() -> None:
    assert tally(("a",), {}).precision is None
