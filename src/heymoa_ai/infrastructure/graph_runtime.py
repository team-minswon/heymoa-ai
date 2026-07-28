"""그래프 둘이 함께 쓰는 실행 자원.

분석 그래프와 채팅 그래프가 각자 모델·프롬프트·콜백 팩토리를 인자로 받던 것을 묶습니다.
생성자가 이것 하나를 받으면 인자 수가 줄고, 무엇이 한 벌로 움직이는지가 드러납니다.
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from heymoa_ai.infrastructure.prompts import PromptSource, ResolvedPrompt, StaticPrompts

__all__ = ["ChatModel", "GraphRuntime", "ToolCallingModel"]


class ChatModel(Protocol):
    """LangChain 쪽 시그니처가 넓어서 positional-only + kwargs로 열어야 `ChatOpenAI`가 맞습니다."""

    async def ainvoke(self, input: Any, /, *args: Any, **kwargs: Any) -> Any: ...


class ToolCallingModel(ChatModel, Protocol):
    """도구를 묶을 수 있는 모델입니다. 채팅 그래프만 요구합니다."""

    def bind_tools(self, tools: Any, /, *args: Any, **kwargs: Any) -> Any: ...


@dataclass(frozen=True, slots=True)
class GraphRuntime[ModelT: ChatModel]:
    model: ModelT
    prompts: PromptSource = field(default_factory=StaticPrompts)
    callback_factory: Callable[[], list[Any]] = list
    """**턴마다 새 핸들러를 받습니다.** 하나를 나눠 쓰면 `last_trace_id`가 남의 턴을
    가리켜서 지연 점수가 엉뚱한 trace에 붙습니다."""

    async def resolve(self, name: str, fallback: str) -> ResolvedPrompt:
        """프롬프트 조회를 스레드로 뺍니다.

        Langfuse SDK가 동기라, 냉시작·캐시 미스에 그대로 부르면 이벤트 루프를 붙들어
        같은 워커의 다른 SSE 응답까지 지연시킵니다. 분석은 섹션 셋이 병렬로 돌아 더 그렇습니다.
        """
        return await asyncio.to_thread(self.prompts.resolve, name, fallback)
