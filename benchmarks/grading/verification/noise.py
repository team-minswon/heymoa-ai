"""잡음 바닥을 잽니다. 같은 입력을 판정자에게 다시 물어 두 채점의 등급 평균 차이를 봅니다.

두 채점 모두 등급이 있는 단위만 비교합니다. 한쪽이 결측인 단위를 넣으면 결측이 차이로 보입니다.
"""

from collections.abc import Iterable, Sequence
from contextlib import aclosing

from benchmarks.budget.meter import Meter
from benchmarks.experiment.recording import Row
from benchmarks.grading.grades import GradeRecord
from benchmarks.grading.models.judge import Grader
from benchmarks.grading.run import Graded, grade_units

__all__ = [
    "GradeKey",
    "grade_key",
    "grade_until_refused",
    "graded_keys",
    "mean_grade",
    "noise_floor",
]

type GradeKey = tuple[str, str, str]
"""판정 단위 하나의 조건·케이스·단위 id 입니다."""


async def grade_until_refused(
    graded: Graded, judge: Grader, meter: Meter, rows: Iterable[Row]
) -> list[GradeRecord]:
    """상한에 걸린 단위에서 멈춥니다. 검증은 못 한 단위를 결측으로 채워 비교하지 않습니다."""
    records = []
    async with aclosing(grade_units(graded, judge, meter, rows)) as units:
        async for record in units:
            records.append(record)
            if meter.refusal is not None:
                break
    return records


def noise_floor(first: Sequence[GradeRecord], second: Sequence[GradeRecord]) -> float | None:
    """두 채점이 함께 판정한 단위의 등급 평균 차이입니다. 함께 판정한 단위가 없으면 해당 없음입니다."""
    shared = graded_keys(first) & graded_keys(second)
    left = mean_grade(record for record in first if grade_key(record) in shared)
    right = mean_grade(record for record in second if grade_key(record) in shared)
    return None if left is None or right is None else abs(left - right)


def grade_key(record: GradeRecord) -> GradeKey:
    return (record.condition, record.case_id, record.unit_id)


def graded_keys(records: Iterable[GradeRecord]) -> set[GradeKey]:
    """등급이 있는 단위의 키입니다. 한쪽이라도 결측인 단위는 두 채점의 비교에서 뺍니다."""
    return {grade_key(record) for record in records if record.grade is not None}


def mean_grade(records: Iterable[GradeRecord]) -> float | None:
    grades = [record.grade for record in records if record.grade is not None]
    return sum(grades) / len(grades) if grades else None
