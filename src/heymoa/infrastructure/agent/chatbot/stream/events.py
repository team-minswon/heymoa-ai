"""LangGraph 스트림을 우리 사건으로 옮깁니다.

**노드 이름을 모릅니다.** 어느 노드가 무슨 역할인지는 `NodeRoles`로 받습니다.
갈래를 늘려도 이 파일이 안 바뀌는 이유입니다.

도구 카드의 문구는 `tool_cards.py`가 갖습니다. 여기 남은 것은 어느 스트림에서 온
무엇인지를 가리는 일뿐입니다.
"""

from collections.abc import Callable, Iterator, Mapping
from typing import Any

from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage
from langgraph.types import StreamMode

from heymoa.application.dto.turn_events import TextDelta, ThinkingDelta, TurnEvent
from heymoa.application.services.chat_references import ChatReferences
from heymoa.infrastructure.agent.chatbot.state import MESSAGES, PROVIDER_MESSAGES
from heymoa.infrastructure.agent.chatbot.stream.roles import NodeRoles
from heymoa.infrastructure.agent.chatbot.stream.tool_cards import ToolCards
from heymoa.infrastructure.agent.chatbot.visible_text import to_visible_text
from heymoa.infrastructure.tools.catalog import ToolCatalog

__all__ = ["MODES", "GraphEvents"]

MODES: list[StreamMode] = ["messages", "updates"]
"""이 파일이 번역하는 스트림 둘입니다. 하나만 요청하면 어느 스트림에서 온 것인지가
같이 오지 않아서 `translate_event`가 가릴 수 없습니다."""


class GraphEvents:
    def __init__(
        self,
        catalog: ToolCatalog,
        roles: NodeRoles,
        skips: Callable[[str], bool],
        narration_chars: int,
        references: ChatReferences,
    ) -> None:
        self._roles = roles
        self._narration_chars = narration_chars
        self._cards = ToolCards(catalog, skips, references)
        self._narrated: dict[tuple[str, ...], list[str]] = {}

    def expect_result(self, tool_call_id: str) -> None:
        """시작 사건을 **다른 스트림이** 낸 호출입니다. 결과만 이 스트림이 냅니다."""
        self._cards.expect_result(tool_call_id)

    def translate_event(
        self, mode: str, namespace: tuple[str, ...], item: Any
    ) -> Iterator[TurnEvent]:
        """어느 스트림에서 온 것인지로 번역기를 고릅니다. 부르는 쪽은 모드를 모릅니다."""
        if mode == MODES[0]:
            yield from self.from_messages(namespace, item)
        else:
            yield from self.from_updates(namespace, item)

    def from_messages(self, namespace: tuple[str, ...], item: Any) -> Iterator[TurnEvent]:
        if not isinstance(item, tuple) or len(item) != 2:
            return
        chunk, metadata = item
        # 조각만 흘립니다. 완성된 답도 같은 스트림으로 와서, 안 거르면 두 번 나갑니다.
        if not isinstance(chunk, AIMessageChunk) or not isinstance(metadata, Mapping):
            return
        text = to_visible_text(chunk.content)
        if not text:
            return
        node = str(metadata.get("langgraph_node", ""))
        if node in self._roles.answers:
            yield TextDelta(text)
        elif node in self._roles.narrates:
            self._narrated.setdefault(namespace, []).append(text)

    def from_updates(self, namespace: tuple[str, ...], item: Any) -> Iterator[TurnEvent]:
        if not isinstance(item, Mapping):
            return
        for node, payload in item.items():
            if not isinstance(payload, Mapping):
                continue
            yield from self._from_node(str(node), namespace, payload)

    def _from_node(
        self, node: str, namespace: tuple[str, ...], payload: Mapping[str, Any]
    ) -> Iterator[TurnEvent]:
        messages = payload.get(MESSAGES) or payload.get(PROVIDER_MESSAGES) or []
        for message in messages:
            if (
                isinstance(message, AIMessage)
                and node in self._roles.narrates | self._roles.answers
            ):
                yield from self._flush_narration(node, namespace, message)
                yield from self._cards.started_events(message)
            elif isinstance(message, ToolMessage):
                event = self._cards.finished_event(message)
                if event is not None:
                    yield event

    def _flush_narration(
        self, node: str, namespace: tuple[str, ...], message: AIMessage
    ) -> Iterator[TurnEvent]:
        """모아 둔 계획 문장을 도구 호출이 확정될 때 흘립니다.

        **`TextDelta`가 아니라 `ThinkingDelta`입니다.** 도구를 부르기 직전에 흘리는 문장은
        답이 아니라 계획이고, 예전에는 답변 본문과 같은 채널로 나가서 web이 가를 수 없었습니다.

        도구를 **안** 부르는 턴에서는 이 자리를 안 지납니다 — 그때 그 문장은 곧 답이라
        `TextDelta`로 흘러야 합니다. 그 갈림이 `message.tool_calls` 조건입니다.
        """
        if node not in self._roles.narrates or not message.tool_calls:
            return
        buffered = "".join(self._narrated.pop(namespace, []))
        if buffered:
            yield ThinkingDelta(_clip(buffered, self._narration_chars))


def _clip(text: str, limit: int) -> str:
    """화면 단계 줄은 자르는 곳이 없어서 여기서 자릅니다. 실제로 80자짜리가 세 줄로 접혔습니다."""
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "…"
