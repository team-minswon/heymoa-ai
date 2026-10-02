"""산출 하나를 루브릭으로 판정합니다.

**판정 지시는 한국어이고 이 레포가 소유합니다.** 라이브러리 기본 영어 지시는 한국어 산출을 못
갈랐습니다(`ResponseRelevancy`). 기존 실시간 판정자와 같은 배선(도구 호출로 구조화 출력)을 씁니다.
"""

from dataclasses import dataclass
from typing import Protocol

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from benchmarks.grading.models.client import ask_judge
from benchmarks.grading.models.rubric import FixTag, GateAnswer, Judgment, Rubric, Scale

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

    def __init__(self, model: BaseChatModel, rubric: Rubric, scale: Scale) -> None:
        self._model = model
        self._system = render_system(rubric, scale)

    async def grade(self, subject: Subject) -> Judgment:
        """단위 하나의 등급입니다.

        Raises:
            JudgeError: 판정자 답이 판정 형식에 안 맞습니다.
        """
        messages = [SystemMessage(self._system), HumanMessage(render_subject(subject))]
        answer = await ask_judge(self._model, Judgment, messages)
        if answer.output is None:
            raise JudgeError(answer.error)
        return answer.output


def render_system(rubric: Rubric, scale: Scale) -> str:
    """판정자 지시입니다. 등급의 뜻, 자리 기준선, 답하는 법 순서입니다."""
    tags = "·".join(tag.value for tag in FixTag)
    return (
        f"{render_grades(rubric, scale)}\n\n"
        "## 답하는 법\n"
        f"등급 하나, 고칠 곳 태그 하나({tags}), 이유를 냅니다. 5 면 태그는 없음입니다. "
        "3 이면 고칠 한 곳을 태그와 이유에 적습니다. 맥락에 없는 사실을 근거로 삼지 않습니다. "
        "이유는 한국어 한두 문장입니다."
        f"{_QUALITY_CHECKS if rubric.quality_checks else ''}"
        f"{_render_gates(rubric)}"
    )


_QUALITY_CHECKS = (
    " 안전·schema·내용 보존 실패 여부와 사용자에게 노출되는 "
    "원문에서 발견한 humanize-korean S1·S2 발생 수도 함께 냅니다. 후처리한 문장으로 원문의 "
    "의미·수치·날짜·고유명사·인용 변경을 가리지 않습니다."
)


def _render_gates(rubric: Rubric) -> str:
    """등급과 따로 참·거짓·해당 없음으로 답할 칸입니다. 루브릭에 없으면 싣지 않습니다."""
    if not rubric.gates:
        return ""
    answers = "·".join(answer.value for answer in GateAnswer)
    asked = "\n".join(f"- {field}: {question}" for field, question in rubric.gates.items())
    return (
        f"\n\n## 따로 판정할 것\n아래 칸마다 {answers} 중 하나를 냅니다. "
        "참으로 낸 칸은 이유에 그 줄을 적습니다.\n"
        f"{asked}"
    )


def render_grades(rubric: Rubric, scale: Scale) -> str:
    """판정자 지시의 앞부분입니다. 판정 단위, 등급의 뜻, 자리 기준선입니다."""
    meaning = "\n".join(f"- {grade}: {scale.grades[grade]}" for grade in sorted(scale.grades))
    baseline = "\n".join(f"- {grade}: {rubric.grades[grade]}" for grade in sorted(rubric.grades))
    return (
        "당신은 회의 도구가 낸 산출을 그 도구를 쓰는 사람의 입장에서 판정합니다. "
        f"판정 단위는 {rubric.unit}입니다.\n\n"
        f"## 등급의 뜻\n{meaning}\n\n"
        f"## 이 자리의 등급 기준선\n{baseline}"
    )


def render_subject(subject: Subject) -> str:
    return f"## 맥락\n{subject.context}\n\n## 판정할 산출\n{subject.output}"
