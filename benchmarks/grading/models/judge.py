"""산출 하나를 루브릭으로 판정합니다.

**판정 지시는 이 레포가 소유합니다.** 라이브러리 기본 영어 지시는 한국어 산출을 못 갈랐습니다
(`ResponseRelevancy`). 문장과 라벨은 언어마다 `JudgeText` 에서 읽습니다. 기존 실시간 판정자와 같은
배선(도구 호출로 구조화 출력)을 씁니다.
"""

from dataclasses import dataclass
from typing import Protocol

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from benchmarks.grading.models.client import ask_judge
from benchmarks.grading.models.judge_text import JudgeText
from benchmarks.grading.models.rubric import Judgment, Rubric, Scale

__all__ = [
    "Grader",
    "Judge",
    "JudgeError",
    "Subject",
    "render_grades",
    "render_subject",
    "render_system",
]


class JudgeError(RuntimeError):
    """판정자가 형식에 맞는 답을 못 냈습니다. 그 단위는 결측으로 셉니다."""


@dataclass(frozen=True, slots=True)
class Subject:
    """판정할 단위 하나입니다."""

    unit_id: str
    context: str
    """판정자가 근거로 삼을 것입니다. 전사·질문·모델이 받은 근거입니다."""

    output: str
    """판정할 산출입니다."""


class Grader(Protocol):
    """판정 단위 하나에 등급을 매기는 판정자입니다. `Judge`·`CodexJudge` 가 이 모양입니다."""

    async def grade(self, subject: Subject) -> Judgment: ...


class Judge:
    """루브릭 하나로 판정합니다."""

    def __init__(self, model: BaseChatModel, rubric: Rubric, scale: Scale, text: JudgeText) -> None:
        self._model = model
        self._text = text
        self._wire = text.wire_model()
        self._system = render_system(rubric, scale, text)

    async def grade(self, subject: Subject) -> Judgment:
        """단위 하나의 등급입니다.

        Raises:
            JudgeError: 판정자 답이 판정 형식에 안 맞습니다.
        """
        messages = [
            SystemMessage(self._system),
            HumanMessage(render_subject(subject, self._text)),
        ]
        answer = await ask_judge(self._model, self._wire, messages)
        if answer.output is None:
            raise JudgeError(answer.error)
        return self._text.to_judgment(answer.output.model_dump())


def render_system(rubric: Rubric, scale: Scale, text: JudgeText) -> str:
    """판정자 지시입니다. 등급의 뜻, 자리 기준선, 답하는 법 순서입니다."""
    tags = text.label_separator.join(text.tag_labels())
    return (
        f"{render_grades(rubric, scale, text)}\n\n"
        f"{text.answer.format(tags=tags)}"
        f"{text.quality_checks if rubric.quality_checks else ''}"
        f"{_render_gates(rubric, text)}"
    )


def _render_gates(rubric: Rubric, text: JudgeText) -> str:
    """등급과 따로 답할 칸입니다. 루브릭에 없으면 싣지 않습니다."""
    if not rubric.gates:
        return ""
    answers = text.label_separator.join(text.answer_labels())
    asked = "\n".join(f"- {field}: {question}" for field, question in rubric.gates.items())
    return text.gates.format(answers=answers, asked=asked)


def render_grades(rubric: Rubric, scale: Scale, text: JudgeText) -> str:
    """판정자 지시의 앞부분입니다. 판정 단위, 등급의 뜻, 자리 기준선입니다."""
    meaning = "\n".join(f"- {grade}: {scale.grades[grade]}" for grade in sorted(scale.grades))
    baseline = "\n".join(f"- {grade}: {rubric.grades[grade]}" for grade in sorted(rubric.grades))
    return (
        f"{text.intro.format(unit=rubric.unit)}\n\n"
        f"{text.grades_heading}\n{meaning}\n\n"
        f"{text.baseline_heading}\n{baseline}"
    )


def render_subject(subject: Subject, text: JudgeText) -> str:
    return text.subject.format(context=subject.context, output=subject.output)
