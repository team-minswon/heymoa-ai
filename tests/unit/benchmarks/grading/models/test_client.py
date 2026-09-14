"""판정자 클라이언트가 무엇을 안 싣는가. 실제 호출은 하지 않습니다.

**인스턴스에 값이 붙어 있는 것과 그 값이 요청에 실리는 것은 다릅니다.** 그래서
속성이 아니라 나갈 본문을 봅니다.
"""

from typing import Any

import httpx
from langchain_core.messages import HumanMessage
from langchain_openai import ChatOpenAI

from benchmarks.grading.models.client import ask_judge, build_judge_model
from benchmarks.grading.models.rubric import FixTag, Judgment
from tests.unit.benchmarks.gateway import ToolCallGateway

JUDGE_TIMEOUT_SECONDS = 60.0


def _payload() -> dict[str, Any]:
    model = build_judge_model(
        "google/gemini-2.5-flash",
        "sk-test",
        "https://gw.example/api/v1",
        timeout_seconds=JUDGE_TIMEOUT_SECONDS,
    )
    assert isinstance(model, ChatOpenAI)
    return model._get_request_payload([HumanMessage("안녕하세요")], stop=None)  # noqa: SLF001


def test_판정자_요청은_허용_provider_목록을_안_싣는다() -> None:
    """서비스 통제선은 회의 전사가 나가도 되는 범위입니다. 판정자 모델이 그 목록 밖의
    계열이면 매칭이 0이라 매 판정이 404가 됩니다.
    """
    assert "provider" not in _payload().get("extra_body", {})


def test_판정자_요청은_추론_강도를_안_싣는다() -> None:
    """우리가 바꿔가며 재는 값이 자에도 물리면 자와 대상이 함께 움직입니다."""
    assert "reasoning" not in _payload()


def _gateway_model(gateway: ToolCallGateway) -> ChatOpenAI:
    return build_judge_model(
        "google/gemini-2.5-flash",
        "sk-test",
        "http://gateway.test/v1",
        timeout_seconds=5.0,
        max_retries=0,
        http_async_client=httpx.AsyncClient(transport=gateway),
    )


async def test_형식에_맞는_답은_스키마로_받는다() -> None:
    gateway = ToolCallGateway({"grade": 4, "fix_tag": "표현", "reason": "다듬으면 됩니다"})
    answer = await ask_judge(_gateway_model(gateway), Judgment, [HumanMessage("판정")])
    assert answer.output == Judgment(grade=4, fix_tag=FixTag.WORDING, reason="다듬으면 됩니다")


async def test_형식이_틀린_답은_출력_없이_사유를_남긴다() -> None:
    gateway = ToolCallGateway({"reason": "등급이 빠졌습니다"})
    answer = await ask_judge(_gateway_model(gateway), Judgment, [HumanMessage("판정")])
    assert (answer.output, answer.error.startswith("판정 형식이 아닙니다")) == (None, True)


async def test_형식이_틀린_답도_도구_인자_원문을_남긴다() -> None:
    gateway = ToolCallGateway({"reason": "등급이 빠졌습니다"})
    answer = await ask_judge(_gateway_model(gateway), Judgment, [HumanMessage("판정")])
    assert answer.raw == {"reason": "등급이 빠졌습니다"}
