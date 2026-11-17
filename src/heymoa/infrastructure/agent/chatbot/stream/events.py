"""LangGraph 스트림을 우리 사건으로 옮깁니다."""

import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import replace
from typing import Any

from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage
from langgraph.types import StreamMode

from heymoa.application.dto.turn_events import TextDelta, ThinkingDelta, ToolStarted, TurnEvent
from heymoa.application.services.chat.chat_references import ChatReferences
from heymoa.infrastructure.agent.chatbot.citation_marks import MarkStripper, strip_marks
from heymoa.infrastructure.agent.chatbot.graph_state import MESSAGES, PLAN, PROVIDER_MESSAGES
from heymoa.infrastructure.agent.chatbot.stream.progress_lines import ProgressMoments
from heymoa.infrastructure.agent.chatbot.stream.tool_cards import ToolCards
from heymoa.infrastructure.agent.chatbot.stream.wording import (
    count_internal_terms,
    count_reference_numbers,
    rename_reference_numbers,
)
from heymoa.infrastructure.agent.chatbot.visible_text import (
    holds_as_plan,
    round_break,
    to_visible_text,
)
from heymoa.infrastructure.rendering.plan import todo_line
from heymoa.infrastructure.tools.catalog import ToolCatalog
from heymoa.infrastructure.tools.plan import plan_lines, todo_name
from heymoa.infrastructure.tools.result import ToolResult

__all__ = ["MODES", "GraphEvents"]

MODES: list[StreamMode] = ["messages", "updates"]
"""이 파일이 번역하는 스트림 모드 둘입니다."""


class GraphEvents:
    def __init__(
        self,
        catalog: ToolCatalog,
        skips: Callable[[str], bool],
        references: ChatReferences,
        *,
        answers: frozenset[str],
        hold_chars: int,
        narrates: frozenset[str] = frozenset(),
        holds: frozenset[str] = frozenset(),
        report_leak: Callable[[], None] = lambda: None,
        hands_back: Callable[[str], bool] | None = None,
        delegates: Callable[[str], bool] = lambda name: False,
        progress: ProgressMoments | None = None,
        report_wording: Callable[[int, int], None] = lambda numbers, terms: None,
        kinds: Mapping[str, str] | None = None,
    ) -> None:
        """Args:
        answers: 최종 답을 쓰는 노드입니다. 응답의 앞머리 `hold_chars` 자까지 붙잡고, 그 안에 도구 호출
            조각이 오면 그 글을 진행 줄로 보냅니다. 넘거나 호출 없이 끝나면 답으로 흘립니다.
        hold_chars: 답 노드 응답의 앞머리를 붙잡는 글자 수입니다.
        narrates: 도구를 부르기 전 계획을 쓰는 노드입니다. 호출이 확정될 때 그 문장을 진행 줄로 흘립니다.
        holds: 답을 쓰지만 노드가 끝날 때 한 번에 흘리는 노드입니다.
        report_leak: 답으로 흘리기 시작한 응답이 도구를 부르고 끝났을 때 부릅니다.
        hands_back: 결과를 돌려주는 호출(보고·핸드오프)을 가립니다. 이것만 부른 응답의 앞 문장은 버립니다.
            주지 않으면 단계 줄로 서지 않는 호출 전부로 봅니다.
        delegates: 탐색 agent 에 맡기는 호출을 가립니다.
        progress: 모델 문장이 없는 시점의 고정 진행 줄입니다. 없으면 내지 않습니다.
        report_wording: 화면에 낸 진행 줄·단계 줄마다 회의록 번호 수와 내부 말 수를 받습니다.
        """
        self._kinds = kinds
        self._phrases = catalog.phrases
        self._answers = answers
        self._narrates = narrates
        self._holds = holds
        self._skips = skips
        self._hands_back = hands_back or skips
        self._delegates = delegates
        self._progress = progress or ProgressMoments()
        self._report_wording = report_wording
        self._references = references
        self._cards = ToolCards(catalog, skips, references)
        self._narrated: set[str] = set()
        """이 턴에 진행 줄로 낸 계획 문장입니다."""
        self._marks = MarkStripper(self._renamed)
        self._last_line: str | None = None
        """바로 앞에 낸 진행 줄입니다. 다른 사건이 끼면 비웁니다."""
        self._hold_chars = hold_chars
        self._report_leak = report_leak
        self._opening: str | None = ""
        """답 노드 응답의 붙잡은 앞머리입니다. None 이면 이미 답으로 흘리는 중입니다."""
        self._planning = False
        """붙잡는 동안 이 응답의 도구 호출 조각을 봤는지입니다."""
        self._answered = ""
        """이 턴에 흘린 답의 마지막 글자입니다."""
        self._streamed = ""
        """이 턴에 답으로 흘린 글 전부입니다."""
        self._round_open = True
        self._settled: set[tuple[str, str, str]] = set()
        """진행 줄로 이미 알린 할 일(번호·화면 이름·상태)입니다."""
        self._listed: tuple[str, ...] = ()
        """진행 줄로 알린 할 일 목록(화면 이름 순서)입니다. 목록이 바뀔 때만 다시 알립니다."""
        self._concluded: set[str] = set()
        """결론 줄을 낸 위임입니다."""

    def continue_answer(self, answered: str) -> None:
        """승인 앞 조각이 흘린 답을 알립니다. 재개 조각의 첫 답이 그 끝에 이어집니다."""
        self._answered = answered[-1:]
        self._streamed = answered
        self._round_open = True

    @property
    def streamed_answer(self) -> str:
        """이 턴에 답으로 흘린 글 전부를 돌려줍니다(승인 앞 조각 포함)."""
        return self._streamed

    def expect_result(self, tool_call_id: str) -> None:
        """시작 사건을 다른 스트림이 낸 호출을 알립니다. 결과만 이 스트림이 냅니다."""
        self._cards.expect_result(tool_call_id)

    def translate_event(
        self, mode: str, namespace: tuple[str, ...], item: Any
    ) -> Iterator[TurnEvent]:
        """스트림 모드에 맞는 번역기로 사건을 옮깁니다."""
        events = (
            self.from_messages(namespace, item)
            if mode == MODES[0]
            else self.from_updates(namespace, item)
        )
        for event in events:
            self._count_wording(event)
            shown = self._on_screen(event)
            if isinstance(shown, ThinkingDelta) and shown.text == self._last_line:
                continue
            self._last_line = shown.text if isinstance(shown, ThinkingDelta) else None
            yield shown

    def _renamed(self, text: str) -> str:
        """답 조각의 맨 번호를 화면 말로 바꾸고, 바꾼 수를 셉니다."""
        if numbers := count_reference_numbers(text, self._references):
            self._report_wording(numbers, 0)
        return rename_reference_numbers(text, self._references, kinds=self._kinds)

    def _narrate(self, content: Any) -> Iterator[TurnEvent]:
        """도구 앞 계획 문장을 진행 줄 하나로 흘립니다. 같은 문장은 한 번만 흘립니다."""
        for sentence in _SENTENCES.split(strip_marks(to_visible_text(content))):
            if (sentence := sentence.strip()) and sentence not in self._narrated:
                self._narrated.add(sentence)
                yield ThinkingDelta(_line(sentence))

    def _on_screen(self, event: TurnEvent) -> TurnEvent:
        """진행 줄과 단계 줄의 맨 번호를 화면 말로 바꿉니다. 세는 것은 바꾸기 전 글로 합니다."""
        if isinstance(event, ThinkingDelta):
            return replace(
                event,
                text=rename_reference_numbers(event.text, self._references, kinds=self._kinds),
            )
        if isinstance(event, ToolStarted) and event.summary:
            return replace(
                event,
                summary=rename_reference_numbers(
                    event.summary, self._references, kinds=self._kinds
                ),
            )
        return event

    def _count_wording(self, event: TurnEvent) -> None:
        """화면에 서는 진행 줄과 단계 줄에 사용자가 모르는 말이 섞였는지 셉니다."""
        if isinstance(event, ThinkingDelta):
            text = event.text
        elif isinstance(event, ToolStarted) and event.summary:
            text = event.summary
        else:
            return
        numbers = count_reference_numbers(text, self._references)
        if self._kinds is None:
            self._report_wording(numbers, count_internal_terms(text))
        elif numbers:
            self._report_wording(numbers, 0)

    def from_messages(self, namespace: tuple[str, ...], item: Any) -> Iterator[TurnEvent]:
        if not isinstance(item, tuple) or len(item) != 2:
            return
        chunk, metadata = item
        if not isinstance(chunk, AIMessageChunk) or not isinstance(metadata, Mapping):
            return
        text = to_visible_text(chunk.content)
        node = str(metadata.get("langgraph_node", ""))
        if node in self._answers:
            yield from self._answer_chunk(text, bool(chunk.tool_call_chunks))
        if node in self._narrates and self._calls_back(chunk):
            yield from _thinking(self._progress.reporting_line())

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
            if isinstance(message, AIMessage):
                self._progress.record_delegations(
                    str(call["id"])
                    for call in message.tool_calls
                    if self._delegates(str(call["name"]))
                )
            if isinstance(message, AIMessage) and node in self._holds:
                yield from self._settle_answer(message)
                yield from self._cards.started_events(message)
            elif isinstance(message, AIMessage) and node in self._answers:
                yield from self._finish_answer(message)
                yield from self._cards.started_events(message)
            elif isinstance(message, AIMessage) and node in self._narrates:
                yield from self._flush_narration(message)
                yield from self._cards.started_events(message)
            elif isinstance(message, ToolMessage):
                event = self._cards.finished_event(message)
                if event is not None:
                    yield event
                done = str(message.tool_call_id)
                result = ToolResult.from_artifact(message.artifact)
                shown = self._cards.shows_outcome(str(message.name))
                if result is not None and done not in self._concluded and not shown:
                    self._concluded.add(done)
                    yield from _thinking(result.outcome)
                yield from _thinking(self._progress.answering_line_after(done))
        yield from self._todo_progress(payload.get(PLAN))

    def _todo_progress(self, plan: object) -> Iterator[TurnEvent]:
        """새 할 일 목록을 번호 목록으로 한 번 흘리고, 끝난 할 일마다 진행 줄 하나를 흘립니다."""
        if not isinstance(plan, list):
            return
        listed = tuple(todo_name(todo, phrases=self._phrases) for todo in plan)
        if listed != self._listed and any(todo.get("status") == "pending" for todo in plan):
            self._listed = listed
            yield ThinkingDelta(_line(plan_lines(plan, phrases=self._phrases)))
        for at, todo in enumerate(plan):
            key = (
                str(todo.get("id")),
                todo_name(todo, phrases=self._phrases),
                str(todo.get("status")),
            )
            if todo.get("status") == "pending" or key in self._settled:
                continue
            self._settled.add(key)
            yield ThinkingDelta(_line(todo_line(at, todo, phrases=self._phrases)))
        yield from _thinking(self._progress.answering_line_for_plan(plan))

    def _answer_chunk(self, text: str, calls: bool) -> Iterator[TurnEvent]:
        """답 노드의 조각을 처리합니다. 앞머리는 도구를 부르는 응답인지 드러날 때까지 붙잡습니다."""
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
        """답 노드의 응답 하나를 끝냅니다. 붙잡은 채 끝났으면 완성된 응답으로 답인지 계획인지 정합니다."""
        streamed = self._opening is None
        self._opening, self._planning = "", False
        if not streamed:
            yield from self._settle_answer(message)
            return
        yield from self._answer_delta(self._marks.flush())
        self._round_open = True
        if message.tool_calls:
            self._report_leak()

    def _settle_answer(self, message: AIMessage) -> Iterator[TurnEvent]:
        """완성된 응답 하나를 흘립니다. 도구를 같이 불렀으면 그 글을 진행 줄로 흘립니다."""
        if message.tool_calls:
            yield from self._narrate(message.content)
            return
        text = strip_marks(to_visible_text(message.content))
        yield from self._answer_delta(self._renamed(text))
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

    def _flush_narration(self, message: AIMessage) -> Iterator[TurnEvent]:
        """하위 agent 의 도구 호출이 확정된 응답의 계획 문장을 진행 줄로 흘립니다."""
        if not message.tool_calls:
            return
        if all(self._hands_back(str(call["name"])) for call in message.tool_calls):
            return
        yield from self._narrate(message.content)

    def _calls_back(self, chunk: AIMessageChunk) -> bool:
        """이 조각이 결과를 돌려주는 호출을 시작했는지 봅니다."""
        return any(self._hands_back(str(call.get("name") or "")) for call in chunk.tool_call_chunks)


_SENTENCES = re.compile(r"(?<=[.!?。！？])\s+|\n+")
"""계획 문장을 진행 줄로 나누는 자리입니다. 문장 끝 부호 뒤의 공백과 줄바꿈입니다."""


def _thinking(line: str | None) -> Iterator[ThinkingDelta]:
    """고정 진행 줄이 있으면 냅니다."""
    if line:
        yield ThinkingDelta(_line(line))


def _line(text: str) -> str:
    """생각 줄 하나의 끝에 개행을 붙입니다."""
    return text + "\n"
