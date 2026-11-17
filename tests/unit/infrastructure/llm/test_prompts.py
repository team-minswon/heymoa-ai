"""yml 프롬프트 원천과, 그 프롬프트로 부르는 호출의 메시지 순서·metadata 를 봅니다. 실제 모델은 부르지 않습니다."""

import hashlib
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.runnables import Runnable, RunnableConfig, RunnableLambda

from heymoa.infrastructure.llm.prompts.source import (
    ResolvedPrompt,
    StaticPrompts,
    call_linked,
    per_run,
    stable,
)

FALLBACKS = {"chat/meeting": "코드-상수"}


async def test_코드_상수_구현은_담긴_값을_그대로_돌려준다() -> None:
    resolved = await StaticPrompts(FALLBACKS).resolve("chat/meeting")

    digest = hashlib.sha256("코드-상수".encode()).hexdigest()
    assert (resolved.name, resolved.text, resolved.version) == (
        "chat/meeting",
        "코드-상수",
        f"sha256:{digest}",
    )


async def test_모르는_이름은_조용히_비우지_않는다() -> None:
    """빈 지시로 모델을 부르면 답이 엉뚱해지고 원인을 찾을 자리가 없습니다."""
    with pytest.raises(KeyError):
        await StaticPrompts(FALLBACKS).resolve("chat/없음")


STABLE = stable(SystemMessage("지시"))
PER_RUN = per_run(SystemMessage("전사"))
HISTORY = [HumanMessage("질문")]


def _capture() -> tuple[Runnable[Any, Any], list[Any], list[RunnableConfig]]:
    """모델 자리입니다. 받은 입력과 config 를 모아 둡니다."""
    seen: list[Any] = []
    configs: list[RunnableConfig] = []

    async def run(value: Any, config: RunnableConfig) -> AIMessage:
        seen.append(value)
        configs.append(config)
        return AIMessage("답")

    return RunnableLambda(run), seen, configs


async def test_배포마다_바뀌는_것이_실행마다_바뀌는_것보다_앞에_간다() -> None:
    """**캐시가 앞에서부터 일치하는 구간만 먹습니다.** 뒤집혀도 오류가 안 나고 요금만 오릅니다."""
    model, seen, _ = _capture()

    await call_linked(model, ResolvedPrompt("chat/note", "지시"), STABLE, PER_RUN, HISTORY)

    assert [m.content for m in seen[0]] == ["지시", "전사", "질문"]


async def test_호출에_프롬프트_이름과_버전을_싣는다() -> None:
    model, _, configs = _capture()
    prompt = ResolvedPrompt("chat/note", "지시")

    await call_linked(model, prompt, STABLE, PER_RUN, HISTORY)

    metadata = configs[0]["metadata"]
    assert (metadata["prompt"], metadata["prompt_version"]) == ("chat/note", prompt.version)
