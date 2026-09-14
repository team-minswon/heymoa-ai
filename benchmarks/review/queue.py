"""사람이 볼 단위를 고르고 결과 폴더에 한 파일로 남깁니다.

사람은 두 계열이 갈린 것·1·5 경계·불확실 표시·주입을 못 잡은 단위만 봅니다. 나머지는 모델끼리 거른
것입니다. 확정 제외로 표시된 단위는 사람이 봐도 확정할 수 없어 오지 않고, 한쪽이 판정에 실패한 단위는
불일치가 아니라 결측이라 일치 측정(`agreement.py`)의 결측률로 셉니다.
"""

import json
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.review.annotation import MODEL_DRAFT, AnchorAnnotation, Annotation
from benchmarks.settings import ReviewQueueSettings

__all__ = [
    "InjectedUnit",
    "ReviewQueue",
    "ReviewReason",
    "select_review_items",
    "write_review_queue",
]


# 큐의 까닭·항목·결과는 큐 파일 모양이 바뀔 때 같이 바뀌어 한 파일에 둡니다.
class ReviewReason(StrEnum):
    """사람 큐에 들어온 까닭입니다. 선언 순서가 상한에 걸릴 때 먼저 남기는 순서입니다.

    주입을 못 잡은 단위가 먼저입니다 — 그 루브릭의 지표를 채택 판단에 못 쓰게 됩니다. 1·5 경계가
    다음입니다 — 앵커 재현이 1·5 를 정확히 요구합니다.
    """

    INJECTION_MISSED = "주입을 못 잡음"
    BOUNDARY = "등급 경계 불일치"
    DISAGREEMENT = "등급 차가 큼"
    AMBIGUOUS = "불확실 표시"


@dataclass(frozen=True, slots=True)
class InjectedUnit:
    """주입한 단위 하나의 기준 등급과 주입 뒤 등급입니다."""

    condition: str
    case_id: str
    unit_id: str
    rubric: str
    injection: str
    baseline: int | None
    injected: int | None

    def is_missed(self, min_drop: int) -> bool:
        """주입 뒤 등급이 기준보다 `min_drop` 만큼 안 떨어졌으면 참입니다. 한쪽이라도 등급이 없으면 결측이라 거짓입니다."""
        if self.baseline is None or self.injected is None:
            return False
        return self.baseline - self.injected < min_drop


@dataclass(frozen=True, slots=True)
class ReviewItem:
    condition: str
    case_id: str
    unit_id: str
    rubric: str
    reasons: tuple[ReviewReason, ...]
    annotations: tuple[Annotation, ...] = ()
    """두 계열의 주석입니다. 주입 항목은 비어 있습니다."""

    injection: InjectedUnit | None = None


@dataclass(frozen=True, slots=True)
class ReviewQueue:
    items: tuple[ReviewItem, ...]
    overflow: int
    """상한을 넘어 큐에 싣지 못한 수입니다."""

    cap: int


def select_review_items(
    annotations: Iterable[AnchorAnnotation],
    injected: Iterable[InjectedUnit],
    settings: ReviewQueueSettings,
) -> ReviewQueue:
    """사람이 볼 단위를 까닭의 순서대로 상한까지 고릅니다. 같은 까닭 안에서는 조건·케이스·단위 순입니다."""
    candidates = [
        item for annotation in annotations if (item := _annotation_item(annotation, settings))
    ]
    candidates += [
        ReviewItem(
            unit.condition,
            unit.case_id,
            unit.unit_id,
            unit.rubric,
            (ReviewReason.INJECTION_MISSED,),
            injection=unit,
        )
        for unit in injected
        if unit.is_missed(settings.injection_min_drop)
    ]
    ranked = _rank(candidates)
    cap = settings.max_items
    return ReviewQueue(tuple(ranked[:cap]), max(0, len(ranked) - cap), cap)


def _rank(candidates: list[ReviewItem]) -> list[ReviewItem]:
    order = list(ReviewReason)
    return sorted(
        candidates,
        key=lambda item: (
            min(order.index(reason) for reason in item.reasons),
            item.condition,
            item.case_id,
            item.unit_id,
        ),
    )


def _annotation_item(
    annotation: AnchorAnnotation, settings: ReviewQueueSettings
) -> ReviewItem | None:
    if annotation.limit:
        return None
    reasons = _disagreements(annotation, settings)
    if annotation.is_uncertain(settings.uncertainty_markers):
        reasons.append(ReviewReason.AMBIGUOUS)
    if not reasons:
        return None
    return ReviewItem(
        annotation.condition,
        annotation.case_id,
        annotation.unit_id,
        annotation.rubric,
        tuple(reasons),
        (annotation.first, annotation.second),
    )


def _disagreements(
    annotation: AnchorAnnotation, settings: ReviewQueueSettings
) -> list[ReviewReason]:
    gap = annotation.grade_gap
    if not gap:
        return []
    reasons = []
    if {annotation.first.grade, annotation.second.grade} & set(settings.boundary_grades):
        reasons.append(ReviewReason.BOUNDARY)
    if gap >= settings.large_gap:
        reasons.append(ReviewReason.DISAGREEMENT)
    return reasons


def write_review_queue(folder: Path, queue: ReviewQueue) -> Path:
    """큐를 결과 폴더의 사람 큐 파일에 씁니다. 항목마다 한 줄이고 끝에 요약 한 줄입니다.

    줄마다 `kind` 가 `item` 인지 `summary` 인지 적습니다. 읽는 쪽은 `kind` 로 가릅니다.
    """
    lines = [_item_line(item) for item in queue.items]
    lines.append(
        {
            "kind": "summary",
            "selected": len(queue.items),
            "overflow": queue.overflow,
            "cap": queue.cap,
        }
    )
    path = ExperimentFolder(folder).review_queue
    path.write_text(
        "".join(json.dumps(line, ensure_ascii=False, sort_keys=True) + "\n" for line in lines),
        encoding="utf-8",
    )
    return path


def _item_line(item: ReviewItem) -> dict[str, Any]:
    injection = item.injection
    return {
        "kind": "item",
        "condition": item.condition,
        "case_id": item.case_id,
        "unit_id": item.unit_id,
        "rubric": item.rubric,
        "reasons": [reason.value for reason in item.reasons],
        "annotations": [_annotation_line(annotation) for annotation in item.annotations],
        "injection": None
        if injection is None
        else {
            "name": injection.injection,
            "baseline": injection.baseline,
            "injected": injection.injected,
        },
    }


def _annotation_line(annotation: Annotation) -> dict[str, Any]:
    judgment = annotation.judgment
    return {
        "model": annotation.model,
        "grade": annotation.grade,
        "fix_tag": None if judgment is None else judgment.fix_tag.value,
        "reason": "" if judgment is None else judgment.reason,
        "failure": annotation.failure,
        "interpretation": MODEL_DRAFT,
    }
