"""LangGraph 스트림을 우리 사건으로 옮깁니다.

노드 이름은 조립하는 쪽이 역할별로 넘깁니다. 도구 카드의 문구는 `tool_cards.py` 가 갖습니다.
답의 인용 표식(`[N3]`)은 여기서 걷습니다. 세션마다 새로 만들어서 붙잡아 둔 꼬리가 턴을 건너지 않습니다.
"""

from collections.abc import Callable, Iterator, Mapping
from dataclasses import replace
from typing import Any

from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage
from langgraph.types import StreamMode

from heymoa.application.dto.turn_events import TextDelta, ThinkingDelta, ToolStarted, TurnEvent
from heymoa.application.services.chat.chat_references import ChatReferences
from heymoa.infrastructure.agent.chatbot.citation_marks import MarkStripper, strip_marks
from heymoa.infrastructure.agent.chatbot.state import MESSAGES, PLAN, PROVIDER_MESSAGES
from heymoa.infrastructure.agent.chatbot.stream.progress_lines import ProgressMoments
from heymoa.infrastructure.agent.chatbot.stream.tool_cards import ToolCards
from heymoa.infrastructure.agent.chatbot.stream.wording import (
    NARRATION,
    count_internal_terms,
    count_reference_numbers,
    narration_paragraph,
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
"""이 파일이 번역하는 스트림 둘입니다. 하나만 요청하면 어느 스트림에서 온 것인지가
같이 오지 않아서 `translate_event`가 가릴 수 없습니다."""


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
        explores: frozenset[str] = frozenset(),
        holds: frozenset[str] = frozenset(),
        report_leak: Callable[[], None] = lambda: None,
        hands_back: Callable[[str], bool] | None = None,
        delegates: Callable[[str], bool] = lambda name: False,
        progress: ProgressMoments | None = None,
        report_wording: Callable[[int, int], None] = lambda numbers, terms: None,
    ) -> None:
        """Args:
        answers: 최종 답을 쓰는 노드. 응답의 앞머리 `hold_chars` 자까지는 붙잡고, 그 안에 도구 호출
            조각이 오면 그 글은 계획 문장이라 진행 줄로 보냅니다. 넘거나 호출 없이 끝나면 답으로 흘립니다.
        hold_chars: 답 노드 응답의 앞머리를 붙잡는 글자 수입니다.
        narrates: 도구를 부르기 전 계획을 쓰는 노드. 호출이 확정될 때 그 문장을 답에 한 문단으로 흘립니다.
        explores: `narrates` 중 탐색 agent 노드. 그 문장은 탐색이 답을 돌려줄 때(`NARRATION`) 흘립니다 —
            함께 도는 탐색과 계획 갈래의 탐색이 저장되는 답과 같은 순서로 서게 하려는 것입니다.
        holds: 답을 쓰지만 노드가 끝낼 때 한 번에 흘리는 노드. 노드 안에서 답을 고쳐 쓰는 자리라
            조각을 흘리면 고치기 전 답이 나갑니다.
        report_leak: 답으로 흘리기 시작한 응답이 도구를 부르고 끝났을 때 부릅니다. 앞머리보다 긴
            계획 문장이 답에 샌 것입니다.
        hands_back: 결과를 돌려주는 호출(보고·핸드오프)을 가립니다. 이것만 부른 응답의 앞 문장은 버립니다.
            주지 않으면 단계 줄로 서지 않는 호출 전부로 봅니다.
        delegates: 탐색 agent 에 맡기는 호출을 가립니다. 고정 진행 줄의 위임 묶음을 엽니다.
        progress: 모델 문장이 없는 시점의 고정 진행 줄입니다. 없으면 내지 않습니다.
        report_wording: 화면에 낸 진행 줄·단계 줄 하나마다 회의록 번호 수와 내부 말 수를 받습니다. 글은 고치지 않습니다.
        """
        self._answers = answers
        self._narrates = narrates
        self._explores = explores
        self._holds = holds
        self._skips = skips
        self._hands_back = hands_back or skips
        self._delegates = delegates
        self._progress = progress or ProgressMoments()
        self._report_wording = report_wording
        self._references = references
        self._cards = ToolCards(catalog, skips, references)
        self._told: set[str] = set()
        """계획 문장을 흘린 탐색 답입니다. 같은 답이 하위 그래프와 부모 갱신으로 두 번 옵니다."""
        self._marks = MarkStripper(self._renamed)
        self._last_line: str | None = None
        """바로 앞에 낸 진행 줄입니다. 다른 사건이 끼면 비웁니다."""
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
        """진행 줄로 이미 알린 할 일(번호·화면 이름·상태)입니다. 다시 계획하며 목표만 고쳐도 다시 서지 않습니다. 계획 갈래와 그 바깥 갱신에 같은 목록이 두 번 실립니다."""
        self._listed: tuple[str, ...] = ()
        """진행 줄로 알린 할 일 목록(화면 이름 순서)입니다. 목록이 바뀔 때만 다시 알립니다."""
        self._concluded: set[str] = set()
        """결론 줄을 낸 위임입니다. 같은 결과가 하위 그래프와 부모 갱신으로 두 번 옵니다."""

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
        events = (
            self.from_messages(namespace, item)
            if mode == MODES[0]
            else self.from_updates(namespace, item)
        )
        for event in events:
            self._count_wording(event)
            shown = self._on_screen(event)
            # 바로 앞 진행 줄과 같은 줄은 내지 않습니다. 같은 때를 알리는 자리가 둘인 갱신에서 같은 줄이 두 번 섰습니다.
            if isinstance(shown, ThinkingDelta) and shown.text == self._last_line:
                continue
            self._last_line = shown.text if isinstance(shown, ThinkingDelta) else None
            yield shown

    def _renamed(self, text: str) -> str:
        """답 조각의 맨 번호를 화면 말로 바꿉니다. 바꾼 수는 진행 줄과 같은 지표에 셉니다."""
        if numbers := count_reference_numbers(text, self._references):
            self._report_wording(numbers, 0)
        return rename_reference_numbers(text, self._references)

    def _narrate(self, content: Any) -> Iterator[TurnEvent]:
        """도구 앞 계획 문장을 답에 한 문단으로 흘립니다. 같은 문장은 한 번만 섭니다.

        저장되는 답(`TURN_CONTENT`)도 같은 함수로 같은 글을 둡니다. 생각 접이식에는 단계 줄과 계획 줄만 남습니다.
        """
        said = narration_paragraph(self._streamed, content, self._references)
        if not said:
            return
        text = to_visible_text(content)
        self._report_wording(
            count_reference_numbers(text, self._references), count_internal_terms(text)
        )
        self._answered = said[-1]
        self._streamed += said
        self._round_open = False
        yield TextDelta(said)

    def _on_screen(self, event: TurnEvent) -> TurnEvent:
        """진행 줄과 단계 줄의 맨 번호를 화면 말로 바꿉니다. 세는 것은 바꾸기 전 글로 합니다."""
        if isinstance(event, ThinkingDelta):
            return replace(event, text=rename_reference_numbers(event.text, self._references))
        if isinstance(event, ToolStarted) and event.summary:
            return replace(event, summary=rename_reference_numbers(event.summary, self._references))
        return event

    def _count_wording(self, event: TurnEvent) -> None:
        """화면에 서는 줄에 사용자가 모르는 말이 섞였는지 셉니다. 진행 줄과 단계 줄만 봅니다."""
        if isinstance(event, ThinkingDelta):
            text = event.text
        elif isinstance(event, ToolStarted) and event.summary:
            text = event.summary
        else:
            return
        numbers = count_reference_numbers(text, self._references)
        self._report_wording(numbers, count_internal_terms(text))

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
                yield from self._flush_narration(node, message)
                yield from self._cards.started_events(message)
            elif isinstance(message, ToolMessage):
                event = self._cards.finished_event(message)
                if event is not None:
                    yield event
                done = str(message.tool_call_id)
                said = message.additional_kwargs.get(NARRATION)
                if isinstance(said, list) and done not in self._told:
                    self._told.add(done)
                    for text in said:
                        yield from self._narrate(text)
                result = ToolResult.from_artifact(message.artifact)
                shown = self._cards.shows_outcome(str(message.name))
                if result is not None and done not in self._concluded and not shown:
                    self._concluded.add(done)
                    yield from _thinking(result.outcome)
                yield from _thinking(self._progress.answering_line_after(done))
        # 계획이 끝난 갱신에는 마지막 할 일의 위임과 결과가 같이 실립니다. 그것을 먼저 닫아야
        # 「답」 줄이 계획 끝에서 한 번만 섭니다.
        yield from self._todo_progress(payload.get(PLAN))

    def _todo_progress(self, plan: object) -> Iterator[TurnEvent]:
        """새 할 일 목록을 마크다운 번호 목록으로 한 번, 끝난 할 일마다 진행 줄 하나를 흘립니다. 예: 1. 완료 — 계약서 검토."""
        if not isinstance(plan, list):
            return
        listed = tuple(todo_name(todo) for todo in plan)
        if listed != self._listed and any(todo.get("status") == "pending" for todo in plan):
            self._listed = listed
            yield ThinkingDelta(_line(plan_lines(plan)))
        for at, todo in enumerate(plan):
            key = (str(todo.get("id")), todo_name(todo), str(todo.get("status")))
            if todo.get("status") == "pending" or key in self._settled:
                continue
            self._settled.add(key)
            yield ThinkingDelta(_line(todo_line(at, todo)))
        yield from _thinking(self._progress.answering_line_for_plan(plan))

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

    def _flush_narration(self, node: str, message: AIMessage) -> Iterator[TurnEvent]:
        """도구 호출이 확정된 응답의 계획 문장을 답에 한 문단으로 흘립니다(provider 가 저장되는 답에 같은 글을 둡니다).

        도구 없이 끝낸 응답의 글은 오케스트레이터에게 하는 보고라 흘리지 않습니다. 탐색 agent 의 문장은 그 탐색이
        답을 돌려줄 때 흘립니다(`NARRATION`). 결과를 돌려주는 호출(보고·핸드오프)만 부른 응답의 앞 문장은
        내부 답이라 버립니다.
        """
        if node in self._explores or not message.tool_calls:
            return
        if all(self._hands_back(str(call["name"])) for call in message.tool_calls):
            return
        yield from self._narrate(message.content)

    def _calls_back(self, chunk: AIMessageChunk) -> bool:
        """이 조각이 보고처럼 결과를 돌려주는 호출을 시작했나. 이름은 호출의 첫 조각에만 실립니다."""
        return any(self._hands_back(str(call.get("name") or "")) for call in chunk.tool_call_chunks)


def _thinking(line: str | None) -> Iterator[ThinkingDelta]:
    """고정 진행 줄이 있으면 냅니다."""
    if line:
        yield ThinkingDelta(_line(line))


def _line(text: str) -> str:
    """생각 줄 하나의 끝에 개행을 둡니다. 줄이 이어 붙어도(코얼레싱·화면) 경계가 남습니다."""
    return text + "\n"
