"""Codex 구독 판정자가 지시를 어떻게 싣고 답을 어떻게 읽는가. 실제 codex 는 부르지 않습니다."""

import json
from collections.abc import Mapping
from typing import Any

import pytest
from langchain_core.messages import HumanMessage

from benchmarks.grading.claims.model_io.outputs import ClaimLabel, SupportLabel
from benchmarks.grading.models.client import ask_judge
from benchmarks.grading.models.codex import CodexJudge, CodexStructuredModel
from benchmarks.grading.models.judge import JudgeError, Subject, render_system
from benchmarks.grading.models.judge_text import load_judge_text
from benchmarks.grading.models.rubric import FixTag, GateAnswer, load_rubric, load_scale
from heymoa.domain.value_objects.language import Language

KO = load_judge_text(Language.KO)

SUBJECT = Subject("e1", "## 관계 ADDRESSES\n성립: 문제에 답합니다.", "결정 → 이슈")


class _Codex:
    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.prompts: list[str] = []
        self.schemas: list[Mapping[str, Any]] = []

    async def __call__(self, prompt: str, schema: Mapping[str, Any]) -> str:
        self.prompts.append(prompt)
        self.schemas.append(schema)
        return self.answer


def _judge(codex: _Codex) -> CodexJudge:
    return CodexJudge(codex, render_system(load_rubric("analysis-item"), load_scale(), KO), KO)


async def test_답을_등급으로_읽는다() -> None:
    codex = _Codex(json.dumps({"grade": 2, "fix_tag": "대상", "reason": "같은 주제일 뿐입니다."}))
    assert (await _judge(codex).grade(SUBJECT)).grade == 2


async def test_고칠_곳_태그를_읽는다() -> None:
    codex = _Codex(json.dumps({"grade": 3, "fix_tag": "종류", "reason": "방향이 반대입니다."}))
    assert (await _judge(codex).grade(SUBJECT)).fix_tag is FixTag.KIND


async def test_지시에_자리_기준선과_판정할_간선을_싣는다() -> None:
    codex = _Codex(json.dumps({"grade": 5, "fix_tag": "없음", "reason": "맞습니다."}))
    await _judge(codex).grade(SUBJECT)
    rubric = load_rubric("analysis-item")
    assert rubric.grades[1] in codex.prompts[0] and SUBJECT.output in codex.prompts[0]


async def test_출력_스키마는_등급_태그_이유를_모두_요구한다() -> None:
    codex = _Codex(json.dumps({"grade": 5, "fix_tag": "없음", "reason": "맞습니다."}))
    await _judge(codex).grade(SUBJECT)
    assert set(codex.schemas[0]["required"]) == {"grade", "fix_tag", "reason"}


async def test_범위_밖_등급은_판정_실패다() -> None:
    codex = _Codex(json.dumps({"grade": 7, "fix_tag": "없음", "reason": "?"}))
    with pytest.raises(JudgeError):
        await _judge(codex).grade(SUBJECT)


async def test_json_이_아닌_답은_판정_실패다() -> None:
    with pytest.raises(JudgeError):
        await _judge(_Codex("등급은 5입니다")).grade(SUBJECT)


async def test_gate_칸은_스키마에서_필수다() -> None:
    chat = load_rubric("chat-turn")
    codex = _Codex(json.dumps({"grade": 5, "fix_tag": "없음", "reason": "맞습니다."}))
    await CodexJudge(codex, render_system(chat, load_scale(), KO), KO, chat.gates).grade(SUBJECT)
    assert set(chat.gates) <= set(codex.schemas[0]["required"])


async def test_gate_칸은_해당_없음을_고를_수_있다() -> None:
    chat = load_rubric("chat-turn")
    codex = _Codex(json.dumps({"grade": 5, "fix_tag": "없음", "reason": "맞습니다."}))
    await CodexJudge(codex, render_system(chat, load_scale(), KO), KO, chat.gates).grade(SUBJECT)
    assert "해당 없음" in codex.schemas[0]["properties"]["stale_as_current"]["enum"]


def _structured(codex: _Codex) -> CodexStructuredModel:
    return CodexStructuredModel(run=codex)


_LABEL = {"reason": "[1] 이 말합니다.", "status": "판정함", "label": "인용이 뒷받침함"}


async def test_구조화_출력_대역은_답을_스키마로_읽는다() -> None:
    codex = _Codex(json.dumps(_LABEL | {"evidence_numbers": [1]}))
    answer = await ask_judge(_structured(codex), ClaimLabel, [HumanMessage("주장")])
    assert answer.output is not None and answer.output.label is SupportLabel.CITED


async def test_구조화_출력_대역은_엄격한_스키마를_넘긴다() -> None:
    codex = _Codex(json.dumps(_LABEL | {"evidence_numbers": [1]}))
    await ask_judge(_structured(codex), ClaimLabel, [HumanMessage("주장")])
    assert codex.schemas[0]["additionalProperties"] is False


async def test_구조화_출력_대역은_메시지를_지시로_싣는다() -> None:
    codex = _Codex(json.dumps(_LABEL | {"evidence_numbers": [1]}))
    await ask_judge(_structured(codex), ClaimLabel, [HumanMessage("배포는 금요일입니다")])
    assert "배포는 금요일입니다" in codex.prompts[0]


async def test_구조화_출력_대역의_형식_틀린_답은_판정_실패다() -> None:
    codex = _Codex(json.dumps({"reason": "칸이 빠졌습니다"}))
    answer = await ask_judge(_structured(codex), ClaimLabel, [HumanMessage("주장")])
    assert answer.output is None and answer.error


async def test_영어_판정자의_gate_라벨을_내부_값으로_옮긴다() -> None:
    chat = load_rubric("chat-turn")
    english = load_judge_text(Language.EN)
    answer = {"grade": 5, "fix_tag": "none", "reason": "Fine.", "stale_as_current": "false"}
    answer |= {"outside_scope_undisclosed": "not applicable"}
    judge = CodexJudge(_Codex(json.dumps(answer)), "system", english, chat.gates)
    assert (await judge.grade(SUBJECT)).stale_as_current is GateAnswer.FALSE


async def test_영어_판정자가_라벨_밖의_태그를_내면_판정_실패다() -> None:
    english = load_judge_text(Language.EN)
    answer = json.dumps({"grade": 3, "fix_tag": "speaker", "reason": "Wrong person."})
    with pytest.raises(JudgeError):
        await CodexJudge(_Codex(answer), "system", english).grade(SUBJECT)
