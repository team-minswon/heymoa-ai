"""연구 보고서 결과물 절에 실을 예시를 고릅니다.

**재배포할 수 없는 데이터셋의 본문은 여기서 막습니다** — 카드가 `redistributable` 이 아니면 산출과 판정 이유를
읽지 않고 판정 단위 id 와 케이스의 본문 지문만 넘깁니다.
"""

from pathlib import Path

from benchmarks.datasets.card import DatasetCard
from benchmarks.grading.grades import GradeRecord
from benchmarks.grading.run import load_graded
from benchmarks.report.comparison.alignment import ReportError
from benchmarks.report.publication.contents import NOT_RECORDED, Example, Side
from benchmarks.settings import BenchmarkSettings

__all__ = ["build_examples"]


def build_examples(
    side: Side,
    card: DatasetCard,
    grades: tuple[GradeRecord, ...],
    datasets: Path,
    settings: BenchmarkSettings,
) -> tuple[Example, ...]:
    """설정이 고른 등급마다 첫 판정 단위 하나를 예시로 고릅니다."""
    ordered = sorted(
        (grade for grade in grades if grade.grade is not None),
        key=lambda grade: (grade.condition, grade.case_id, grade.unit_id),
    )
    first: dict[int | None, GradeRecord] = {}
    for grade in ordered:
        first.setdefault(grade.grade, grade)
    picked = [first[value] for value in settings.report.example_grades if value in first]
    shas = side.record.case_content_shas
    if not card.redistributable:
        return tuple(
            Example(grade, shas.get(grade.case_id) or NOT_RECORDED, None) for grade in picked
        )
    outputs = _read_outputs(side.folder, datasets, settings) if picked else {}
    return tuple(
        Example(
            grade,
            shas.get(grade.case_id) or NOT_RECORDED,
            f"{outputs.get((grade.condition, grade.case_id, grade.unit_id), '산출 기록 없음')}"
            f"\n\n판정 이유: {grade.reason}",
        )
        for grade in picked
    )


def _read_outputs(
    folder: Path, datasets: Path, settings: BenchmarkSettings
) -> dict[tuple[str, str, str], str]:
    """판정 단위마다 채점이 본 산출입니다. 채점과 같은 풀이를 써서 예시가 판정한 것과 어긋나지 않습니다."""
    try:
        graded = load_graded(folder, datasets, settings.grading)
        return {
            (row["condition"], row["case_id"], subject.unit_id): subject.output
            for row, subject in graded.units(graded.ok_rows())
        }
    except (OSError, KeyError, ValueError) as error:
        raise ReportError(f"본문 예시를 실으려고 데이터셋을 읽지 못했습니다: {error}") from error
