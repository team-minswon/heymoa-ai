"""앵커 주석 대역입니다. 주석 모델을 부르지 않고 두 주석을 바로 만듭니다."""

from benchmarks.grading.models.rubric import FixTag, Judgment
from benchmarks.review.annotation import AnchorAnnotation, Annotation

__all__ = ["MARKERS", "anchor"]

MARKERS = ("불확실",)
"""테스트가 쓰는 불확실 표시입니다. 설정 값을 조정해도 테스트가 흔들리지 않게 따로 둡니다."""

_SURE = "근거 [1] 이 산출을 그대로 뒷받침합니다"


def _annotation(model: str, grade: int | None, reason: str) -> Annotation:
    if grade is None:
        return Annotation(model, None, "판정 실패: 판정 형식이 아닙니다")
    return Annotation(model, Judgment(grade=grade, fix_tag=FixTag.NONE, reason=reason))


def anchor(
    first: int | None, second: int | None, *, reason: str = _SURE, limit: str = ""
) -> AnchorAnnotation:
    """두 계열이 매긴 등급으로 앵커 주석 하나를 만듭니다. 등급이 비면 그 주석은 판정 실패입니다."""
    return AnchorAnnotation(
        "baseline",
        "syn-deploy-01",
        "batch-1-6",
        "live",
        limit,
        _annotation("openai/codex", first, reason),
        _annotation("anthropic/claude", second, reason),
    )
