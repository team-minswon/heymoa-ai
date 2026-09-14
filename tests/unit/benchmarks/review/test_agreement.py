"""두 주석 모델의 일치입니다. 합의 전 독립 주석 전체에서 셉니다."""

import pytest

from benchmarks.review.agreement import measure_agreement
from tests.unit.benchmarks.review.anchors import anchor

UNITS = [anchor(1, 1), anchor(2, 2), anchor(3, 4), anchor(5, 5), anchor(None, 3)]
"""넷은 둘 다 등급이 있고, 하나는 첫 주석이 판정에 실패했습니다."""


def test_exact_일치는_둘_다_등급이_있는_단위에서_센다() -> None:
    assert measure_agreement(UNITS).exact == 0.75


def test_한_등급_차이까지의_일치를_따로_센다() -> None:
    assert measure_agreement(UNITS).within_one == 1.0


def test_가중_카파는_이차_가중이다() -> None:
    assert measure_agreement(UNITS).weighted_kappa == pytest.approx(18 / 19)


def test_표본_수는_결측을_포함한다() -> None:
    assert measure_agreement(UNITS).samples == 5


def test_결측률은_한쪽이라도_등급이_없는_단위의_비율이다() -> None:
    assert measure_agreement(UNITS).missing_rate == 0.2


def test_혼동행렬은_첫_주석을_행으로_센다() -> None:
    assert measure_agreement(UNITS).confusion[2][3] == 1


def test_모두_같은_등급이면_카파를_내지_않는다() -> None:
    assert measure_agreement([anchor(4, 4), anchor(4, 4)]).weighted_kappa is None


def test_둘_다_등급이_있는_단위가_없으면_일치율을_내지_않는다() -> None:
    assert measure_agreement([anchor(None, 4)]).exact is None
