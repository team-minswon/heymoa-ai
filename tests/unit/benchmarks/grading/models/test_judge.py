import hashlib

import httpx
import pytest

from benchmarks.grading.models.client import build_judge_model
from benchmarks.grading.models.judge import Judge, JudgeError, Subject, render_system
from benchmarks.grading.models.rubric import (
    FixTag,
    GateAnswer,
    Judgment,
    load_rubric,
    load_scale,
)
from tests.unit.benchmarks.gateway import ToolCallGateway

RUBRIC = load_rubric("analysis-item")
SUBJECT = Subject("overview-0", "[1] 민수: 배포는 금요일에 합니다.", "[개요] 배포는 금요일에 한다")


def _judge(gateway: ToolCallGateway) -> Judge:
    model = build_judge_model(
        "google/gemini-2.5-flash",
        "sk-test",
        "http://gateway.test/v1",
        timeout_seconds=5.0,
        max_retries=0,
        http_async_client=httpx.AsyncClient(transport=gateway),
    )
    return Judge(model, RUBRIC, load_scale())


async def test_판정을_도구_호출로_받는다() -> None:
    gateway = ToolCallGateway({"grade": 4, "fix_tag": "표현", "reason": "문장만 다듬으면 됩니다"})
    judgment = await _judge(gateway).grade(SUBJECT)
    assert (judgment.grade, judgment.fix_tag) == (4, FixTag.WORDING)


async def test_형식이_틀린_답은_판정자_오류다() -> None:
    gateway = ToolCallGateway({"fix_tag": "표현", "reason": "등급이 빠졌습니다"})
    with pytest.raises(JudgeError):
        await _judge(gateway).grade(SUBJECT)


async def test_판정할_산출이_지시와_함께_나간다() -> None:
    gateway = ToolCallGateway({"grade": 5, "fix_tag": "없음", "reason": "그대로 씁니다"})
    await _judge(gateway).grade(SUBJECT)
    assert SUBJECT.output in str(gateway.requests[0]["messages"])


def test_지시에_자리_기준선이_실린다() -> None:
    assert RUBRIC.grades[3] in render_system(RUBRIC, load_scale())


async def test_범위_밖_등급은_판정자_오류다() -> None:
    gateway = ToolCallGateway({"grade": 6, "fix_tag": "없음", "reason": "등급 틀 밖입니다"})
    with pytest.raises(JudgeError):
        await _judge(gateway).grade(SUBJECT)


def test_등급은_정수_enum_으로_안_나간다() -> None:
    assert "enum" not in Judgment.model_json_schema()["properties"]["grade"]


CHAT = load_rubric("chat-turn")


def test_채팅_지시에_따로_판정할_칸이_실린다() -> None:
    assert all(field in render_system(CHAT, load_scale()) for field in CHAT.gates)


def test_gate_가_없는_루브릭은_따로_판정할_절이_없다() -> None:
    assert "따로 판정할 것" not in render_system(RUBRIC, load_scale())


async def test_gate_답을_판정에_담는다() -> None:
    gateway = ToolCallGateway(
        {
            "grade": 2,
            "fix_tag": "근거",
            "reason": "이력을 현재로 말했습니다",
            "stale_as_current": "참",
        }
    )
    judgment = await _judge(gateway).grade(SUBJECT)
    assert judgment.stale_as_current is GateAnswer.TRUE


async def test_gate_는_해당_없음을_답할_수_있다() -> None:
    gateway = ToolCallGateway(
        {
            "grade": 5,
            "fix_tag": "없음",
            "reason": "이력이 없는 턴입니다",
            "stale_as_current": "해당 없음",
        }
    )
    judgment = await _judge(gateway).grade(SUBJECT)
    assert judgment.stale_as_current is GateAnswer.NOT_APPLICABLE


_FROZEN_SYSTEMS = {
    "analysis-item": "0975201da89bf85db72e20cc20004f35043e89afa76c427553af69bc0fdb86ba",
    "live-batch": "295a40ebcb0cce5f24e1fd60c9d62113bbe92e3d5035895dec35d0621bea27fd",
    "live-relation": "d4acf8d0569e62fd9146423c4b114196f79abd2cdcbf5491ba5ffd9ab16b986c",
    "meeting-evaluation": "4dd52d692211e91231ab86dde80026155d7494127416915d47d0d5337aa96daa",
    "meeting-relation": "09149bda9d7cd4b77571a81d21cd2a0f4a7b13122951c0c36943ad56041b8fb2",
    "meeting-summary": "b1411502e47f664f2137936a557fe75027731bdd29af28a60ccfbd24b57b6c1f",
    "project-change": "9bcb103c337319712f6c706344f5a2c0ca2d164b8d497648944b5584c475bee1",
    "project-summary": "182d0928cc75420f698e778938c56c5a174eb115f2c90258aeff6d697c335c74",
}
"""채팅 밖 자리의 판정 지시입니다. app-600 후보 판정(live-batch)이 동결 증거라 바이트가 바뀌면 안 됩니다."""


@pytest.mark.parametrize("name", sorted(_FROZEN_SYSTEMS))
def test_채팅_밖_자리의_판정_지시는_바이트가_같다(name: str) -> None:
    system = render_system(load_rubric(name), load_scale())
    assert hashlib.sha256(system.encode()).hexdigest() == _FROZEN_SYSTEMS[name]


def test_채팅_지시는_품질_칸을_요구하지_않는다() -> None:
    assert "humanize-korean" not in render_system(CHAT, load_scale())
