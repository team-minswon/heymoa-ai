"""등급을 두 가지로 셉니다. 주입한 변형이 원 간선보다 내려가는가, 채택 간선 가운데 몇이 맞는가.

맞음은 4~5, 틀림은 1~2, 경계는 3 입니다(`rubrics/live-relation.yaml`). 변형은 원 간선이 맞을 때만
잽니다 — 원 간선이 이미 틀렸으면 더 내려갈 자리가 없습니다.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from statistics import fmean

from benchmarks.grading.edges.injections import Injection

__all__ = ["Tally", "Validity", "tally", "validity"]

_CORRECT = frozenset({4, 5})
_WRONG = frozenset({1, 2})


# 두 셈의 결과 모양은 셈 함수 옆에 둡니다. 따로 가져가는 곳이 없습니다.
@dataclass(frozen=True, slots=True)
class Validity:
    """변형 한 종류의 결과입니다."""

    injection: Injection
    eligible: int
    """원 간선이 맞은 짝 수입니다."""
    lower_share: float | None
    mean_drop: float | None
    passed: bool


def validity(
    pairs: Iterable[tuple[Injection, int, int]], *, min_lower_share: float, min_drop: float
) -> tuple[Validity, ...]:
    """(변형, 원 간선 등급, 변형 등급) 짝을 변형마다 모읍니다.

    원 간선이 맞은 짝에서 변형이 내려간 비율이 `min_lower_share` 이상이고 평균 하락이 `min_drop`
    이상이어야 통과입니다. 맞은 짝이 없으면 잴 수 없어 통과가 아닙니다.
    """
    drops: dict[Injection, list[int]] = {}
    for injection, original, injected in pairs:
        found = drops.setdefault(injection, [])
        if original in _CORRECT:
            found.append(original - injected)
    return tuple(
        _validity_of(injection, drops[injection], min_lower_share, min_drop)
        for injection in Injection
        if injection in drops
    )


def _validity_of(
    injection: Injection, drops: list[int], min_lower_share: float, min_drop: float
) -> Validity:
    if not drops:
        return Validity(injection, 0, None, None, passed=False)
    share = sum(drop > 0 for drop in drops) / len(drops)
    mean = fmean(drops)
    return Validity(
        injection, len(drops), share, mean, share >= min_lower_share and mean >= min_drop
    )


@dataclass(frozen=True, slots=True)
class Tally:
    adopted: int
    correct: int
    wrong: int
    boundary: int
    missing: int

    @property
    def precision(self) -> float | None:
        """판정된 간선 가운데 맞음의 비율입니다."""
        graded = self.adopted - self.missing
        return self.correct / graded if graded else None


def tally(adopted: Iterable[str], grades: Mapping[str, int]) -> Tally:
    """채택 간선 key 를 등급으로 셉니다. 등급이 없는 간선은 결측입니다."""
    keys = tuple(adopted)
    found = [grades[key] for key in keys if key in grades]
    return Tally(
        adopted=len(keys),
        correct=sum(grade in _CORRECT for grade in found),
        wrong=sum(grade in _WRONG for grade in found),
        boundary=sum(grade == 3 for grade in found),
        missing=len(keys) - len(found),
    )
