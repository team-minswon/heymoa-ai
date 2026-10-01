"""대본대로 답하는 채팅 모델과, 자리(지시문 이름)마다 다른 대본을 주는 레지스트리입니다.

오케스트레이터와 탐색 agent 가 한 턴에 번갈아 불리므로, 자리마다 대본을 나눠야 무엇이 무엇을 불렀는지
테스트가 정할 수 있습니다.
"""

import json
from collections.abc import Iterator, Mapping
from typing import Any

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage
from langchain_core.outputs import ChatGenerationChunk

from heymoa.application.policies.nodes import NodeSpec
from heymoa.infrastructure.llm.registry import ModelRegistry

__all__ = ["RoleRegistry", "ScriptedModel"]


class ScriptedModel(BaseChatModel):
    """대본을 차례로 흘립니다. 도구 호출은 호출마다 다른 자리(index)로 흘려 여럿이 한 응답에 섭니다.

    대본이 떨어지면 마지막 답을 되풀이합니다.
    """

    replies: list[AIMessage] = []
    calls: int = 0
    prompts: list[list[BaseMessage]] = []
    bindings: list[dict[str, Any]] = []
    """`bind_tools` 가 받은 도구 이름과 인자입니다. 부를 때마다 하나씩 쌓입니다."""

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "ScriptedModel":
        names = [
            getattr(each, "name", None) or each.get("function", {}).get("name", "")
            for each in tools
        ]
        self.bindings.append({"tools": names, **kwargs})
        return self

    def _generate(self, *args: Any, **kwargs: Any) -> Any:
        raise NotImplementedError("스트리밍만 씁니다")

    def _stream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> Iterator[ChatGenerationChunk]:
        self.prompts.append(list(messages))
        reply = self.replies[min(self.calls, len(self.replies) - 1)]
        object.__setattr__(self, "calls", self.calls + 1)
        text = str(reply.content)
        for at in range(0, len(text), 3):
            yield ChatGenerationChunk(message=AIMessageChunk(content=text[at : at + 3]))
        if reply.tool_calls:
            yield ChatGenerationChunk(
                message=AIMessageChunk(
                    content="",
                    tool_call_chunks=[
                        {
                            "name": call["name"],
                            "args": json.dumps(call["args"], ensure_ascii=False),
                            "id": call["id"],
                            "index": index,
                        }
                        for index, call in enumerate(reply.tool_calls)
                    ],
                    usage_metadata={"input_tokens": 100, "output_tokens": 10, "total_tokens": 110},
                )
            )


class RoleRegistry(ModelRegistry):
    """지시문 이름으로 대본 모델을 고릅니다."""

    def __init__(self, models: Mapping[str, ScriptedModel]) -> None:
        super().__init__(
            "sk-test", "https://gateway.test/api/v1", timeout_seconds=120, providers=("test",)
        )
        self._by_prompt = dict(models)

    def chat_model(
        self,
        spec: NodeSpec,
        *,
        max_retries: int | None = None,
        output_token_limit: int | None = None,
        watch_progress: bool = False,
    ) -> Any:
        """대본이 없는 자리(이 테스트가 안 부르는 provider 같은)에는 빈 답을 주는 모델을 줍니다."""
        return self._by_prompt.get(spec.prompt) or ScriptedModel(replies=[AIMessage("")])
