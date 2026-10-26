"""Jev decisions 클라이언트: 물음 묶음을 한 번에 싣고, 실패는 판정 불가로 옮깁니다."""

import json
from typing import Any

import httpx
import pytest

from heymoa.application.interfaces.live.judge import JudgeQuestion, JudgeUnavailableError
from heymoa.infrastructure.llm.decisions import DECISIONS_PATH, JevDecisions

QUESTIONS = (
    JudgeQuestion("p0", "명제 0 인가", "맞다", "아니다"),
    JudgeQuestion("p1", "명제 1 인가", "맞다", "아니다"),
)


def _judge(handler: httpx.MockTransport) -> JevDecisions:
    client = httpx.AsyncClient(base_url="https://gateway", transport=handler)
    return JevDecisions(client, model="typesafe/jev-1.13", timeout_seconds=1.0)


async def test_물음_묶음을_한_호출에_싣고_점수를_돌려줍니다() -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == DECISIONS_PATH
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"answers": {"p0": {"noul": 0.9}, "p1": {"noul": 0.2}}})

    scores = await _judge(httpx.MockTransport(handler)).score({"transcript": "[1] 말"}, QUESTIONS)

    assert scores == {"p0": 0.9, "p1": 0.2}
    assert seen[0]["model"] == "typesafe/jev-1.13"
    assert set(seen[0]["questions"]) == {"p0", "p1"}
    assert seen[0]["provider"] == {"zdr": True, "data_collection": "deny"}


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500, json={}),
        httpx.Response(200, text="not json"),
    ],
)
async def test_실패는_판정_불가입니다(response: httpx.Response) -> None:
    judge = _judge(httpx.MockTransport(lambda request: response))

    with pytest.raises(JudgeUnavailableError):
        await judge.score({"transcript": "[1] 말"}, QUESTIONS)


async def test_timeout_도_판정_불가입니다() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(JudgeUnavailableError):
        await _judge(httpx.MockTransport(handler)).score({"transcript": "[1] 말"}, QUESTIONS)


async def test_물음이_없으면_부르지_않습니다() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("부르면 안 됩니다")

    assert await _judge(httpx.MockTransport(handler)).score({"transcript": "[1] 말"}, ()) == {}


async def test_답이_빠진_물음은_빼고_나머지_점수를_돌려줍니다() -> None:
    """답 하나가 빠졌다고 판정 전체를 버리면 나머지 물음의 점수까지 잃습니다. 빠진 물음은 부르는 쪽이 통과로 둡니다."""
    response = httpx.Response(200, json={"answers": {"p0": {"noul": 0.9}}})
    judge = _judge(httpx.MockTransport(lambda request: response))

    assert await judge.score({"transcript": "[1] 말"}, QUESTIONS) == {"p0": 0.9}
