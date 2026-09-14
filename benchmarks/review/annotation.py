"""앵커 초안을 두 계열 주석 모델에게 따로 받습니다.

판정자는 이 과정에 들어가지 않습니다 — 판정자 등급으로 앵커를 만들면 판정자 검증이 순환합니다. 두
주석을 대조해 확정할지는 `AnchorAnnotation` 이, 사람이 볼 것은 `benchmarks/review/queue.py` 가 고릅니다.
주석 이유는 모델이 쓴 해석이라 사람에게 보일 때 "모델 초안" 으로 표시합니다.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage

from benchmarks.grading.models.client import ask_judge
from benchmarks.grading.models.rubric import FixTag, Judgment, Rubric, Scale

__all__ = [
    "MODEL_DRAFT",
    "AnchorAnnotation",
    "Annotation",
    "AnnotationInput",
    "Annotator",
    "annotate_anchor",
    "annotation_violation",
    "load_annotation_prompt",
]

_PROMPT = Path(__file__).parents[1] / "grading" / "claims" / "prompts" / "anchor-annotation.md"
"""과제 6 앵커 주석 지시입니다. 판정 계약 초안의 블록을 글자 그대로 옮겼고, 과제 1~5 와 한 폴더에 둡니다."""

MODEL_DRAFT = "모델 초안"
"""주석 이유가 모델이 쓴 해석임을 사람에게 알리는 표시입니다."""


# 주석 한 번의 입력·지시·답은 과제 6 계약이 바뀔 때 같이 바뀌어 한 파일에 둡니다.
@dataclass(frozen=True, slots=True)
class AnnotationInput:
    """판정 단위 하나의 주석 입력입니다. 과제 6 은 산출을 정규화하지 않고 원형 그대로 싣습니다."""

    condition: str
    case_id: str
    unit_id: str
    sections: tuple[tuple[str, str], ...]
    """(태그, 본문) 을 싣는 순서대로 둡니다."""

    preface: str = ""
    """태그 앞에 싣는 자리별 지시 한 줄입니다."""

    missing: tuple[str, ...] = ()
    """비어 있지 않으면 필수 입력이 없어 부르지 않고 입력 불충분으로 남깁니다."""

    limit: str = ""
    """비어 있지 않으면 주석은 받되 자리 루브릭 전체의 앵커로 확정하지 않습니다. 그 까닭입니다."""

    def render(self) -> str:
        tags = "\n".join(f"<{tag}>{body}</{tag}>" for tag, body in self.sections)
        return f"{self.preface}\n{tags}" if self.preface else tags


@dataclass(frozen=True, slots=True)
class AnnotationPrompt:
    """자리 하나의 앵커 주석 지시입니다. 단위마다 입력만 바뀝니다."""

    template: str
    rubric: Rubric
    scale: Scale

    def render(self, unit: AnnotationInput) -> str:
        """지시의 자리 표시를 채웁니다. 입력을 마지막에 넣어 입력 안의 중괄호가 다시 채워지지 않게 합니다."""
        return (
            self.template.replace("{rubric.unit}", self.rubric.unit)
            .replace("{scale.yaml 의 등급 1~5}", _grades(self.scale.grades))
            .replace("{자리 루브릭의 등급 1~5}", _grades(self.rubric.grades))
            .replace("{lane 별}", unit.render())
        )


def load_annotation_prompt(rubric: Rubric, scale: Scale) -> AnnotationPrompt:
    return AnnotationPrompt(_PROMPT.read_text(encoding="utf-8"), rubric, scale)


def _grades(grades: dict[int, str]) -> str:
    return "\n".join(f"- {grade}: {grades[grade]}" for grade in sorted(grades))


@dataclass(frozen=True, slots=True)
class Annotator:
    """주석 모델 하나입니다. 이름은 설정 `annotation.models` 에서, 클라이언트는 부르는 쪽이 세워 넘깁니다."""

    name: str
    model: BaseChatModel


@dataclass(frozen=True, slots=True)
class Annotation:
    """주석 모델 하나의 답입니다. 받지 못했으면 판정이 비고 무엇 때문인지 적습니다."""

    model: str
    judgment: Judgment | None
    failure: str = ""

    @property
    def grade(self) -> int | None:
        return None if self.judgment is None else self.judgment.grade

    def is_uncertain(self, markers: Sequence[str]) -> bool:
        """이유에 불확실 표시가 있으면 참입니다. 표시가 이유 어디에든 부분 문자열로 나오면 셉니다."""
        reason = "" if self.judgment is None else self.judgment.reason
        return any(marker in reason for marker in markers)


@dataclass(frozen=True, slots=True)
class AnchorAnnotation:
    """판정 단위 하나에 두 계열이 따로 매긴 주석입니다."""

    condition: str
    case_id: str
    unit_id: str
    rubric: str
    limit: str
    """비어 있지 않으면 자리 루브릭 전체의 앵커로 확정하지 않습니다(`AnnotationInput.limit`)."""

    first: Annotation
    second: Annotation

    @property
    def grade_gap(self) -> int | None:
        """두 등급의 차입니다. 한쪽이라도 등급이 없으면 해당 없음입니다."""
        first, second = self.first.grade, self.second.grade
        return None if first is None or second is None else abs(first - second)

    def is_uncertain(self, markers: Sequence[str]) -> bool:
        return self.first.is_uncertain(markers) or self.second.is_uncertain(markers)

    def confirm_grade(self, markers: Sequence[str]) -> int | None:
        """앵커로 확정한 등급입니다. 확정하지 않았으면 해당 없음입니다.

        두 주석이 같은 등급이고, 둘 다 불확실 표시가 없고, 확정 제외가 아니어야 합니다. 판정자 앵커
        재현은 가운데 등급을 ±1 까지 통과로 보므로, 앵커 자체가 ±1 로 흔들리면 허용폭이 두 번 들어갑니다.
        """
        if self.limit or self.grade_gap != 0 or self.is_uncertain(markers):
            return None
        return self.first.grade


async def annotate_anchor(
    unit: AnnotationInput, prompt: AnnotationPrompt, annotators: tuple[Annotator, Annotator]
) -> AnchorAnnotation:
    """주석 모델 둘에게 같은 입력을 따로 보냅니다. 한 모델의 실패는 그 주석 하나의 판정 실패로 끝납니다.

    Raises:
        ValueError: 두 주석 모델이 같은 클라이언트입니다. 한 모델이 두 번 매긴 일치는 독립 주석의 일치가 아닙니다.
    """
    first, second = annotators
    if first.model is second.model:
        raise ValueError("앵커 주석 모델 둘은 서로 다른 클라이언트여야 합니다")
    if unit.missing:
        failure = f"입력 불충분: {'·'.join(unit.missing)}"
        pair = (Annotation(first.name, None, failure), Annotation(second.name, None, failure))
    else:
        text = prompt.render(unit)
        pair = (await _annotate(first, text), await _annotate(second, text))
    return AnchorAnnotation(
        unit.condition, unit.case_id, unit.unit_id, prompt.rubric.workflow, unit.limit, *pair
    )


async def _annotate(annotator: Annotator, text: str) -> Annotation:
    try:
        answer = await ask_judge(annotator.model, Judgment, [HumanMessage(text)])
    except Exception as error:  # noqa: BLE001 — 한 모델이 무엇으로 터졌든 그 주석의 판정 실패로 남깁니다.
        return Annotation(annotator.name, None, f"판정 실패: {type(error).__name__}: {error}")
    if answer.output is None:
        return Annotation(annotator.name, None, f"판정 실패: {answer.error}")
    violation = annotation_violation(answer.output)
    if violation:
        return Annotation(annotator.name, None, f"판정 실패: {violation}")
    return Annotation(annotator.name, answer.output)


def annotation_violation(judgment: Judgment) -> str:
    """과제 6 의 필드 간 검사를 어긴 곳입니다. 어긴 곳이 없으면 빈 문자열입니다.

    3 의 태그와 이유가 한 곳을 가리키는지는 태그 이름이 이유에 부분 문자열로 나오는지로 봅니다.
    4 의 태그는 자리 루브릭을 따르므로 보지 않습니다.
    """
    if not judgment.reason.strip():
        return "이유가 비었습니다"
    if judgment.grade == 5 and judgment.fix_tag is not FixTag.NONE:
        return "5 인데 고칠 곳 태그가 있습니다"
    if judgment.grade == 3 and (
        judgment.fix_tag is FixTag.NONE or judgment.fix_tag.value not in judgment.reason
    ):
        return "3 인데 태그와 이유가 고칠 한 곳을 함께 가리키지 않습니다"
    return ""
