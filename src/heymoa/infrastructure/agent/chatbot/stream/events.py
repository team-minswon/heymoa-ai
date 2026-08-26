"""LangGraph 스트림을 우리 사건으로 옮깁니다.

**노드 이름을 모릅니다.** 어느 노드가 무슨 역할인지는 `NodeRoles`로 받습니다.
갈래를 늘려도 이 파일이 안 바뀌는 이유입니다.
"""

import re
from collections.abc import Callable, Iterator, Mapping
from typing import Any

from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage
from langgraph.types import StreamMode

from heymoa.application.dto.turn_events import (
    TextDelta,
    ThinkingDelta,
    ToolFinished,
    ToolStarted,
    ToolStatus,
    TurnEvent,
)
from heymoa.infrastructure.agent.chatbot.state import MESSAGES, PROVIDER_MESSAGES
from heymoa.infrastructure.agent.chatbot.stream.roles import NodeRoles
from heymoa.infrastructure.agent.chatbot.text import text_of
from heymoa.infrastructure.tools.catalog import ToolCatalog
from heymoa.infrastructure.tools.result import ToolResult

__all__ = ["MODES", "SUMMARY_CHARS", "TOOL_FAILED", "GraphEvents"]

MODES: list[StreamMode] = ["messages", "updates"]
"""이 파일이 번역하는 스트림 둘입니다. 하나만 요청하면 어느 스트림에서 온 것인지가
같이 오지 않아서 `translate`가 가릴 수 없습니다."""

SUMMARY_CHARS = 200
"""도구 결과 요약의 상한입니다. 카드 한 줄이고 전문은 모델만 봅니다."""

TOOL_FAILED = "이 도구를 실행하지 못했습니다."
"""우리 도구가 만들지 않은 실패에 쓰는 카드 문구입니다."""

_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
"""요약에서 지웁니다. 사용자에게 보일 자리에 내부 식별자를 싣지 않습니다."""


class GraphEvents:
    def __init__(
        self,
        catalog: ToolCatalog,
        roles: NodeRoles,
        skips: Callable[[str], bool],
    ) -> None:
        """`skips`는 사건으로 내지 않을 도구 이름을 가릅니다.

        핸드오프는 도구로 생겼지만 사용자에게는 도구가 아닙니다. 그 안에서 실제로
        불린 것들이 따로 사건으로 나갑니다.
        """
        self._catalog = catalog
        self._roles = roles
        self._skips = skips
        self._narrated: dict[tuple[str, ...], list[str]] = {}
        # 시작이 말한 한 줄. 끝날 때 건수를 붙여 같은 문장을 더 말하게 합니다.
        self._labels: dict[str, str] = {}
        self._started: set[str] = set()
        self._finished: set[str] = set()

    def expect(self, tool_call_id: str) -> None:
        """시작 사건을 **다른 스트림이** 낸 호출입니다. 결과만 여기서 냅니다.

        승인으로 스트림이 갈리면 시작과 끝이 다른 요청에 실립니다. 안 알려주면 짝 없는
        결과로 보고 버려서, 승인까지 받은 도구의 결과가 화면에 안 뜹니다.
        """
        self._started.add(tool_call_id)

    def translate(self, mode: str, namespace: tuple[str, ...], item: Any) -> Iterator[TurnEvent]:
        """어느 스트림에서 온 것인지로 번역기를 고릅니다. 부르는 쪽은 모드를 모릅니다."""
        if mode == MODES[0]:
            yield from self.messages(namespace, item)
        else:
            yield from self.updates(namespace, item)

    def messages(self, namespace: tuple[str, ...], item: Any) -> Iterator[TurnEvent]:
        if not isinstance(item, tuple) or len(item) != 2:
            return
        chunk, metadata = item
        # 조각만 흘립니다. 완성된 답도 같은 스트림으로 와서, 안 거르면 두 번 나갑니다.
        if not isinstance(chunk, AIMessageChunk) or not isinstance(metadata, Mapping):
            return
        text = text_of(chunk.content)
        if not text:
            return
        node = str(metadata.get("langgraph_node", ""))
        if node in self._roles.answers:
            yield TextDelta(text)
        elif node in self._roles.narrates:
            self._narrated.setdefault(namespace, []).append(text)

    def updates(self, namespace: tuple[str, ...], item: Any) -> Iterator[TurnEvent]:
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
                yield from self._flush(node, namespace, message)
                yield from self._started_events(message)
            elif isinstance(message, ToolMessage):
                event = self._finished_event(message)
                if event is not None:
                    yield event

    def _flush(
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
            yield ThinkingDelta(buffered)

    def _started_events(self, message: AIMessage) -> Iterator[ToolStarted]:
        for call in message.tool_calls:
            call_id = str(call["id"])
            if call_id in self._started or self._skips(str(call["name"])):
                continue
            self._started.add(call_id)
            label = self._catalog.summarize(call["name"], call["args"])
            if label:
                self._labels[call_id] = label
            yield ToolStarted(
                tool_call_id=call_id,
                tool=self._catalog.contract_name(call["name"]),
                summary=label,
                target=self._catalog.target(call["name"], call["args"]),
                args=call["args"],
            )

    def _finished_event(self, message: ToolMessage) -> ToolFinished | None:
        """시작을 낸 호출만 끝을 냅니다.

        지난 턴의 이력이 부모 업데이트에 다시 실려 와도, 핸드오프처럼 사용자에게
        도구가 아닌 것이 답을 되돌려도 여기서 걸립니다.
        """
        call_id = str(message.tool_call_id)
        if call_id not in self._started or call_id in self._finished:
            return None
        self._finished.add(call_id)
        result = ToolResult.of(message.artifact)
        failed = message.status == "error" or (result is not None and result.failed)
        return ToolFinished(
            tool_call_id=call_id,
            status=ToolStatus.ERROR if failed else ToolStatus.SUCCESS,
            summary=self._summary(message, result),
            url=result.url if result is not None else None,
        )

    def _summary(self, message: ToolMessage, result: ToolResult | None) -> str | None:
        """카드에 쓸 한 줄입니다. **없으면 안 만듭니다.**

        ★ **조회 도구의 본문은 여기 안 실립니다.** 그것은 모델에게 주려고 쓴 덤프이지
        사람이 읽을 한 줄이 아닙니다 — 전사 토막, 회의록 마크다운, `- App (APP) · id:`
        같은 것이 그대로, 200자에서 문장 중간에 끊긴 채 화면의 「단계」에 앉았습니다.
        무엇을 하는 중인지는 `tool_call_start` 의 `summarize` 가 이미 말했고, 결과가
        더할 말이 없으면 안 더하는 것이 맞습니다.

        쓰기 도구는 다릅니다. 그쪽 본문은 「APP-1 이슈를 만들었습니다」처럼 **처음부터
        사람에게 쓴 문장**이라 그대로 싣습니다.

        거절과 예외 본문은 모델에게 다시 시키려고 쓴 문장이라 도구 이름 목록이 들어 있습니다.
        """
        if result is None and message.status == "error":
            return TOOL_FAILED
        if not self._catalog.is_write(str(message.name)):
            return self._counted(str(message.tool_call_id), result)
        return _UUID.sub("", str(message.content))[:SUMMARY_CHARS]

    def _counted(self, call_id: str, result: ToolResult | None) -> str | None:
        """시작이 말한 한 줄에 **건수만** 더합니다.

        ★ **뜻을 안 바꿉니다.** 이 값은 끝나는 순간 화면의 그 줄을 대신하므로, 다른 문장을
        쓰면 사용자 눈에는 읽던 글자가 치환됩니다. 「전사 검색」→「전사 검색 · 3건」은
        이어지는 말이고 「전사 검색」→「도구 실행 성공」은 딴말입니다.

        `found` 가 `None` 이면 안 셌다는 뜻이라 아무것도 안 만듭니다 — `0` 과 다릅니다.
        """
        if result is None or result.found is None:
            return None
        label = self._labels.get(call_id)
        return f"{label} · {result.found}건" if label else None
