"""LangGraph 스트림을 우리 사건으로 옮깁니다.

노드 이름은 조립하는 쪽이 역할별로 넘깁니다. 도구 카드의 문구는 `tool_cards.py` 가 갖습니다.
답의 인용 표식(`[N3]`)은 여기서 걷습니다. 세션마다 새로 만들어서 붙잡아 둔 꼬리가 턴을 건너지 않습니다.
"""

from collections.abc import Callable, Iterator, Mapping
from typing import Any

from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage
from langgraph.types import StreamMode

from heymoa.application.dto.turn_events import TextDelta, ThinkingDelta, TurnEvent
from heymoa.application.services.chat_references import ChatReferences
from heymoa.infrastructure.agent.chatbot.citation_marks import MarkStripper, strip_marks
from heymoa.infrastructure.agent.chatbot.state import MESSAGES, PLAN, PROVIDER_MESSAGES
from heymoa.infrastructure.agent.chatbot.stream.tool_cards import ToolCards
from heymoa.infrastructure.agent.chatbot.visible_text import (
    holds_as_plan,
    round_break,
    to_visible_text,
)
from heymoa.infrastructure.rendering.plan import todo_line
from heymoa.infrastructure.tools.catalog import ToolCatalog

__all__ = ["MODES", "GraphEvents"]

MODES: list[StreamMode] = ["messages", "updates"]
"""이 파일이 번역하는 스트림 둘입니다. 하나만 요청하면 어느 스트림에서 온 것인지가
같이 오지 않아서 `translate_event`가 가릴 수 없습니다."""


class GraphEvents:
    def __init__(
        self,
        catalog: ToolCatalog,
        skips: Callable[[str], bool],
        narration_chars: int,
        references: ChatReferences,
        *,
        answers: frozenset[str],
        hold_chars: int,
        narrates: frozenset[str] = frozenset(),
        holds: frozenset[str] = frozenset(),
        report_leak: Callable[[], None] = lambda: None,
    ) -> None:
        """Args:
        answers: 최종 답을 쓰는 노드. 응답의 앞머리 `hold_chars` 자까지는 붙잡고, 그 안에 도구 호출
            조각이 오면 그 글은 계획 문장이라 진행 줄로 보냅니다. 넘거나 호출 없이 끝나면 답으로 흘립니다.
        hold_chars: 답 노드 응답의 앞머리를 붙잡는 글자 수입니다.
        narrates: 도구를 부르기 전 계획을 쓰는 노드. 모아 두고 호출이 확정될 때 흘립니다.
        holds: 답을 쓰지만 노드가 끝낼 때 한 번에 흘리는 노드. 노드 안에서 답을 고쳐 쓰는 자리라
            조각을 흘리면 고치기 전 답이 나갑니다.
        report_leak: 답으로 흘리기 시작한 응답이 도구를 부르고 끝났을 때 부릅니다. 앞머리보다 긴
            계획 문장이 답에 샌 것입니다.
        """
        self._answers = answers
        self._narrates = narrates
        self._holds = holds
        self._narration_chars = narration_chars
        self._skips = skips
        self._cards = ToolCards(catalog, skips, references)
        self._narrated: dict[tuple[str, ...], list[str]] = {}
        self._marks = MarkStripper()
        self._hold_chars = hold_chars
        self._report_leak = report_leak
        self._opening: str | None = ""
        """답 노드 응답의 붙잡은 앞머리입니다. `None` 이면 이미 답으로 흘리는 중입니다."""
        self._planning = False
        """붙잡는 동안 이 응답의 도구 호출 조각을 봤습니다."""
        self._answered = ""
        """이 턴에 흘린 답의 마지막 글자입니다. 다음 왕복의 답 앞에 줄을 넣을지 봅니다."""
        self._streamed = ""
        """이 턴에 답으로 흘린 글 전부입니다. 저장되는 답이 됩니다."""
        self._round_open = True
        self._settled: set[tuple[str, str, str]] = set()
        """진행 줄로 이미 알린 할 일(번호·목표·상태)입니다. 계획 갈래와 그 바깥 갱신에 같은 목록이 두 번 실립니다."""

    def continue_answer(self, answered: str) -> None:
        """승인 앞 조각이 흘린 답을 알립니다. 재개 조각의 첫 답이 그 끝을 보고 이어집니다."""
        self._answered = answered[-1:]
        self._streamed = answered
        self._round_open = True

    @property
    def streamed_answer(self) -> str:
        """이 턴에 답으로 흘린 글 전부입니다(승인 앞 조각 포함). 저장되는 답은 이것과 같아야 합니다."""
        return self._streamed

    def expect_result(self, tool_call_id: str) -> None:
        """시작 사건을 다른 스트림이 낸 호출입니다. 결과만 이 스트림이 냅니다."""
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
        node = str(metadata.get("langgraph_node", ""))
        if node in self._answers:
            yield from self._answer_chunk(text, bool(chunk.tool_call_chunks))
        elif text and node in self._narrates:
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
        yield from self._todo_progress(payload.get(PLAN))
        messages = payload.get(MESSAGES) or payload.get(PROVIDER_MESSAGES) or []
        for message in messages:
            if isinstance(message, AIMessage) and node in self._holds:
                yield from self._settle_answer(message)
                yield from self._cards.started_events(message)
            elif isinstance(message, AIMessage) and node in self._answers:
                yield from self._finish_answer(message)
                yield from self._cards.started_events(message)
            elif isinstance(message, AIMessage) and node in self._narrates:
                yield from self._flush_narration(node, namespace, message)
                yield from self._cards.started_events(message)
            elif isinstance(message, ToolMessage):
                event = self._cards.finished_event(message)
                if event is not None:
                    yield event

    def _todo_progress(self, plan: object) -> Iterator[TurnEvent]:
        """끝난 할 일마다 진행 줄 하나를 흘립니다. 예: ① 완료 — 계약서 검토."""
        todos = plan if isinstance(plan, list) else []
        for at, todo in enumerate(todos):
            key = (str(todo.get("id")), str(todo.get("goal")), str(todo.get("status")))
            if todo.get("status") == "pending" or key in self._settled:
                continue
            self._settled.add(key)
            yield ThinkingDelta(todo_line(at, todo))

    def _answer_chunk(self, text: str, calls: bool) -> Iterator[TurnEvent]:
        """답 노드의 조각입니다. 앞머리는 도구를 부르는 응답인지 드러날 때까지 붙잡습니다."""
        if self._opening is None:
            yield from self._answer_delta(self._marks.feed(text))
            return
        self._planning = self._planning or calls
        if self._planning:
            return
        self._opening += text
        if not holds_as_plan(self._opening, self._hold_chars):
            opening, self._opening = self._opening, None
            yield from self._answer_delta(self._marks.feed(opening))

    def _finish_answer(self, message: AIMessage) -> Iterator[TurnEvent]:
        """답 노드의 응답 하나가 끝났습니다. 붙잡은 채 끝났으면 완성된 응답으로 어느 쪽인지 정합니다."""
        streamed = self._opening is None
        self._opening, self._planning = "", False
        if not streamed:
            yield from self._settle_answer(message)
            return
        # 표식이 되지 못한 꼬리를 도구 카드보다 먼저 흘립니다.
        yield from self._answer_delta(self._marks.flush())
        self._round_open = True
        if message.tool_calls:
            self._report_leak()

    def _settle_answer(self, message: AIMessage) -> Iterator[TurnEvent]:
        """완성된 응답 하나를 흘립니다. 도구를 같이 불렀으면 그 글은 계획 문장이라 진행 줄로 흘립니다.

        핸드오프처럼 단계 줄로 서지 않는 호출이어도 흘립니다. 탐색 agent 의 보고 앞 문장과 달리
        오케스트레이터의 계획 문장은 사용자에게 하는 말입니다.
        """
        text = strip_marks(to_visible_text(message.content))
        if message.tool_calls:
            if text.strip():
                yield ThinkingDelta(_clip(text.strip(), self._narration_chars))
            return
        yield from self._answer_delta(text)
        self._round_open = True

    def _answer_delta(self, text: str) -> Iterator[TurnEvent]:
        """답 조각을 흘립니다. 왕복의 첫 조각이면 앞 왕복의 답과 맞닿는 자리에 줄을 넣습니다."""
        if not text:
            return
        if self._round_open:
            text = round_break(self._answered, text) + text
            self._round_open = False
        self._answered = text[-1]
        self._streamed += text
        yield TextDelta(text)

    def _flush_narration(
        self, node: str, namespace: tuple[str, ...], message: AIMessage
    ) -> Iterator[TurnEvent]:
        """모아 둔 계획 문장을 도구 호출이 확정될 때 `ThinkingDelta` 로 흘립니다.

        도구를 안 부르는 턴에서는 그 문장이 곧 답이라 `TextDelta` 로 흘러야 합니다. 그 갈림이
        `message.tool_calls` 조건입니다. 화면에 단계 줄로 서는 호출이 없으면(탐색 agent 의 보고) 그 앞
        문장은 내부 답이라 버립니다.
        """
        if node not in self._narrates or not message.tool_calls:
            return
        buffered = "".join(self._narrated.pop(namespace, []))
        if all(self._skips(str(call["name"])) for call in message.tool_calls):
            return
        if buffered:
            yield ThinkingDelta(_clip(buffered, self._narration_chars))


def _clip(text: str, limit: int) -> str:
    """화면 단계 줄은 자르는 곳이 없어서 여기서 자릅니다."""
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "…"
