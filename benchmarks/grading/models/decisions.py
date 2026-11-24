"""등급 판정자를 게이트웨이의 결정 모델(decisions)로 부릅니다.

`Judge` 와 같은 답(`Judgment`)이고 묻는 모양만 다릅니다. 등급은 `score`(자리 기준선 다섯 줄), 고칠 곳과
루브릭이 따로 묻는 칸은 `choice` 로 묻습니다. 결정 모델은 이유를 내지 않아 이유 칸은 언어별 고정 문구(`JudgeText.decisions_reason`)입니다.
안전·schema·내용 보존·humanize-korean 칸(`Rubric.quality_checks`)은 묻지 않아 비어 있습니다.

**계측·녹음을 그대로 지납니다.** `open_judge_http` 의 클라이언트로 보내 원장·카세트·`--replay` 가 같습니다.
"""

import math
from collections.abc import Iterable, Mapping
from typing import Any
from urllib.parse import urlsplit

import httpx

from benchmarks.grading.models.judge import JudgeError, Subject, render_subject
from benchmarks.grading.models.judge_text import JudgeText
from benchmarks.grading.models.rubric import Judgment, Rubric
from benchmarks.settings import JudgeSettings
from heymoa.infrastructure.config.settings import LlmSettings
from heymoa.infrastructure.llm.decisions import DECISIONS_PATH
from heymoa.infrastructure.llm.gateway.client_factory import NO_TRAINING

__all__ = ["DecisionsJudge", "build_decisions_judge"]

_REPLAY_ORIGIN = "https://replay.invalid"
"""주소 없이 녹음을 재생할 때의 원점입니다. 카세트 키는 경로만 써서 원점이 달라도 같은 녹음을 찾습니다.
과금 채점은 주소가 없으면 시작 전에 막힙니다."""

_GRADE = "grade"
_FIX_TAG = "fix_tag"


def build_decisions_judge(
    client: httpx.AsyncClient,
    gateway: LlmSettings,
    judge: JudgeSettings,
    rubric: Rubric,
    text: JudgeText,
) -> "DecisionsJudge":
    """설정의 판정자 모델을 게이트웨이 원점의 결정 경로로 세웁니다."""
    origin = urlsplit(gateway.base_url or _REPLAY_ORIGIN)
    return DecisionsJudge(
        client,
        url=f"{origin.scheme}://{origin.netloc}{DECISIONS_PATH}",
        api_key=gateway.api_key.get_secret_value(),
        judge=judge,
        questions=_questions(rubric, text),
        text=text,
    )


class DecisionsJudge:
    """결정 모델 하나로 판정합니다. `Judge` 와 같은 `grade` 를 냅니다."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        url: str,
        api_key: str,
        judge: JudgeSettings,
        questions: Mapping[str, Any],
        text: JudgeText,
    ) -> None:
        self._client = client
        self._url = url
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._judge = judge
        self._questions = questions
        self._text = text

    async def grade(self, subject: Subject) -> Judgment:
        """단위 하나의 등급입니다.

        Raises:
            JudgeError: 답에 물은 칸이 없거나 판정 형식에 안 맞습니다. 호출 자체의 실패는 그대로 올라갑니다.
        """
        body = {
            "model": self._judge.model,
            "state": {"subject": render_subject(subject, self._text)},
            "questions": self._questions,
            "provider": NO_TRAINING,
        }
        response = await self._client.post(
            self._url, json=body, headers=self._headers, timeout=self._judge.timeout_seconds
        )
        response.raise_for_status()
        try:
            answers = response.json()["answers"]
            raw = _raw_judgment(answers, self._questions, self._text.decisions_reason)
            return self._text.to_judgment(raw)
        except (KeyError, TypeError, ValueError) as error:
            raise JudgeError(f"판정 형식이 아닙니다: {type(error).__name__} {error}") from error


def _raw_judgment(answers: Mapping[str, Any], asked: Iterable[str], reason: str) -> dict[str, Any]:
    """결정 답을 판정자가 라벨로 낸 답 모양으로 옮깁니다.

    등급은 기대 점수(0~4 + 1)를 반올림합니다. 가장 확률 높은 등급은 5 로 몰려 쓰지 않습니다.

    Raises:
        KeyError: 물은 칸의 답이 없습니다.
        ValueError: 기대 점수가 0~4 의 수가 아닙니다.
    """
    choices = {key: answers[key]["choice"] for key in asked if key != _GRADE}
    score = answers[_GRADE]["score"]
    if isinstance(score, bool) or not isinstance(score, int | float) or not 0 <= score <= 4:
        raise ValueError(f"기대 점수가 0~4 의 수가 아닙니다: {score!r}")
    return {_GRADE: math.floor(score + 1.5), "reason": reason, **choices}


def _questions(rubric: Rubric, text: JudgeText) -> dict[str, Any]:
    """등급·고칠 곳과 루브릭이 따로 묻는 칸입니다. 등급 지시는 루브릭 지시의 첫 줄(판정 단위)입니다."""
    tags = text.tag_labels()
    answers = text.answer_labels()
    questions: dict[str, Any] = {
        _GRADE: {
            "type": "score",
            "instructions": text.intro.format(unit=rubric.unit),
            "criteria": [rubric.grades[grade] for grade in sorted(rubric.grades)],
        },
        _FIX_TAG: {
            "type": "choice",
            "instructions": text.answer.format(tags=text.label_separator.join(tags)),
            "criteria": {tag: tag for tag in tags},
        },
    }
    for field, question in rubric.gates.items():
        criteria = {answer: answer for answer in answers}
        questions[field] = {"type": "choice", "instructions": question, "criteria": criteria}
    return questions
