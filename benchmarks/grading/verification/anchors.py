"""등급을 아는 산출(앵커)을 판정자가 다시 내는지 봅니다.

앵커는 `--anchors` 로 받거나, 두 계열 주석이 같은 등급으로 확정한 단위에서 만듭니다. 판정자는 앵커를 만드는
데 들어가지 않습니다 — 판정자 등급으로 만들면 재현이 순환합니다.
"""

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from benchmarks.grading.models.judge import Grader, Subject
from benchmarks.review.annotation import MODEL_DRAFT, AnchorAnnotation, Annotation

__all__ = [
    "Anchor",
    "AnchorCheck",
    "check_anchors",
    "confirm_anchors",
    "is_anchor_passed",
    "read_anchors",
    "write_anchors",
]


@dataclass(frozen=True, slots=True)
class Anchor:
    """등급을 알고 있는 산출 하나입니다. `--anchors` 의 jsonl 한 줄입니다."""

    unit_id: str
    grade: int
    context: str
    output: str
    reason: str


@dataclass(frozen=True, slots=True)
class AnchorCheck:
    unit_id: str
    expected: int
    got: int | None
    passed: bool


def is_anchor_passed(expected: int, got: int | None, tolerance: int) -> bool:
    """1 과 5 는 정확히, 가운데는 `tolerance` 등급 차이까지 통과입니다(spec judge 검증)."""
    if got is None:
        return False
    if expected in (1, 5):
        return got == expected
    return abs(got - expected) <= tolerance


def confirm_anchors(
    annotations: Iterable[AnchorAnnotation],
    subjects: Mapping[tuple[str, str, str], Subject],
    markers: Sequence[str],
) -> tuple[Anchor, ...]:
    """두 계열이 확정한 단위를 앵커로 만듭니다. 판정자가 볼 맥락과 산출은 그 단위의 채점 입력입니다.

    Args:
        subjects: 조건·케이스·단위 id 로 찾는 채점 단위입니다.
        markers: 이유에 있으면 같은 등급이어도 확정하지 않는 불확실 표시입니다.

    앵커 id 는 `조건/케이스/단위` 입니다. 단위 id 만으로는 조건·케이스 사이에 겹칩니다.
    """
    anchors = []
    for annotation in annotations:
        grade = annotation.confirm_grade(markers)
        key = (annotation.condition, annotation.case_id, annotation.unit_id)
        subject = subjects.get(key)
        if grade is None or subject is None:
            continue
        reasons = " / ".join(_reason_of(each) for each in (annotation.first, annotation.second))
        unit = "/".join(key)
        anchors.append(
            Anchor(unit, grade, subject.context, subject.output, f"[{MODEL_DRAFT}] {reasons}")
        )
    return tuple(anchors)


def _reason_of(annotation: Annotation) -> str:
    reason = "" if annotation.judgment is None else annotation.judgment.reason
    return f"{annotation.model}: {reason}"


def read_anchors(path: Path) -> tuple[Anchor, ...]:
    """앵커 jsonl 을 읽습니다. 파일이 없으면 빈 묶음입니다."""
    if not path.is_file():
        return ()
    lines = path.read_text(encoding="utf-8").splitlines()
    return tuple(Anchor(**json.loads(line)) for line in lines if line.strip())


def write_anchors(path: Path, anchors: Iterable[Anchor]) -> None:
    """`read_anchors` 가 되읽는 jsonl 로 씁니다. 앞 파일은 덮습니다."""
    lines = (json.dumps(asdict(anchor), ensure_ascii=False, sort_keys=True) for anchor in anchors)
    path.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")


async def check_anchors(
    judge: Grader, anchors: tuple[Anchor, ...], tolerance: int
) -> tuple[AnchorCheck, ...]:
    """앵커마다 판정자를 부릅니다. 판정을 못 한 앵커는 재현하지 못한 것으로 셉니다."""
    checks = []
    for anchor in anchors:
        got = await _grade_or_none(judge, anchor)
        passed = is_anchor_passed(anchor.grade, got, tolerance)
        checks.append(AnchorCheck(anchor.unit_id, anchor.grade, got, passed))
    return tuple(checks)


async def _grade_or_none(judge: Grader, anchor: Anchor) -> int | None:
    try:
        judgment = await judge.grade(Subject(anchor.unit_id, anchor.context, anchor.output))
    except Exception:  # noqa: BLE001 — 무엇으로 터졌든 그 앵커 하나의 재현 실패로 셉니다.
        return None
    return judgment.grade
