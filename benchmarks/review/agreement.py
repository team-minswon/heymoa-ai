"""두 주석 모델의 일치를 잽니다. 합의 전 독립 주석 전체에서 셉니다.

등급은 순서가 있어 이차 가중 κ 입니다. κ 는 우연 일치를 뺀 값이라 exact 일치·혼동행렬·표본 수·결측률과
함께 싣습니다. 사람 큐는 불일치만 모은 조건부 결과라 여기 섞지 않습니다.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from benchmarks.review.annotation import AnchorAnnotation

__all__ = ["Agreement", "measure_agreement", "measure_grade_agreement"]

_GRADES = 5


@dataclass(frozen=True, slots=True)
class Agreement:
    samples: int
    """주석한 단위 수입니다. 결측을 포함합니다."""

    missing: int
    """한쪽이라도 등급이 없는 단위 수입니다."""

    exact: float | None
    within_one: float | None
    weighted_kappa: float | None
    """이차 가중 κ 입니다. 둘 다 등급이 있는 단위가 없거나 우연 기대 불일치가 0 이면 해당 없음입니다."""

    confusion: tuple[tuple[int, ...], ...]
    """행은 첫 주석, 열은 둘째 주석의 등급 1~5 입니다."""

    @property
    def missing_rate(self) -> float | None:
        return self.missing / self.samples if self.samples else None


def measure_agreement(annotations: Iterable[AnchorAnnotation]) -> Agreement:
    return measure_grade_agreement((unit.first.grade, unit.second.grade) for unit in annotations)


def measure_grade_agreement(pairs: Iterable[tuple[int | None, int | None]]) -> Agreement:
    """같은 단위에 두 쪽이 낸 등급의 일치입니다. 한쪽이라도 등급이 없으면 결측입니다."""
    units = list(pairs)
    graded = [
        (first, second) for first, second in units if first is not None and second is not None
    ]
    confusion = [[0] * _GRADES for _ in range(_GRADES)]
    for first, second in graded:
        confusion[first - 1][second - 1] += 1
    count = len(graded)
    return Agreement(
        samples=len(units),
        missing=len(units) - count,
        exact=_rate(sum(first == second for first, second in graded), count),
        within_one=_rate(sum(abs(first - second) <= 1 for first, second in graded), count),
        weighted_kappa=_quadratic_kappa(confusion, count),
        confusion=tuple(tuple(row) for row in confusion),
    )


def _rate(hits: int, count: int) -> float | None:
    return hits / count if count else None


def _quadratic_kappa(confusion: list[list[int]], count: int) -> float | None:
    """가중치의 정규화 상수는 관측·기대에 같이 곱해져 지워지므로 거리 제곱만 씁니다."""
    if not count:
        return None
    rows = [sum(row) for row in confusion]
    columns = [sum(column) for column in zip(*confusion, strict=True)]
    cells = [(i, j) for i in range(_GRADES) for j in range(_GRADES)]
    observed = sum((i - j) ** 2 * confusion[i][j] for i, j in cells)
    expected = sum((i - j) ** 2 * rows[i] * columns[j] / count for i, j in cells)
    return None if expected == 0 else 1 - observed / expected
