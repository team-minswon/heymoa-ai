"""LangGraph 스트림을 우리 사건으로 옮깁니다.

**노드 이름을 모릅니다.** 어느 노드가 무슨 역할인지는 `NodeRoles`로 받습니다.
갈래를 늘려도 이 파일이 안 바뀌는 이유입니다.
"""

import re
from collections.abc import Callable, Iterator, Mapping
from typing import Any

from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage

from heymoa.application.dto.turn_events import (
    TextDelta,
    ToolFinished,
    ToolStarted,
    ToolStatus,
    TurnEvent,
)
from heymoa.infrastructure.agent.state import MESSAGES, PROVIDER_MESSAGES
from heymoa.infrastructure.agent.stream.roles import NodeRoles
from heymoa.infrastructure.tools.catalog import ToolCatalog
from heymoa.infrastructure.tools.result import ToolResult

__all__ = ["SUMMARY_CHARS", "GraphEvents"]

SUMMARY_CHARS = 200
"""도구 결과 요약의 상한입니다. 카드 한 줄이고 전문은 모델만 봅니다."""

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
        self._started: set[str] = set()
        self._finished: set[str] = set()

    def messages(self, namespace: tuple[str, ...], item: Any) -> Iterator[TurnEvent]:
        if not isinstance(item, tuple) or len(item) != 2:
            return
        chunk, metadata = item
        if not isinstance(metadata, Mapping):
            return
        text = _text(chunk)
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
            elif isinstance(message, ToolMessage) and node in self._roles.runs_tools:
                event = self._finished_event(message)
                if event is not None:
                    yield event

    def _flush(
        self, node: str, namespace: tuple[str, ...], message: AIMessage
    ) -> Iterator[TurnEvent]:
        """모아 둔 계획 문장을 도구 호출이 확정될 때 흘립니다."""
        if node not in self._roles.narrates or not message.tool_calls:
            return
        buffered = "".join(self._narrated.pop(namespace, []))
        if buffered:
            yield TextDelta(buffered)

    def _started_events(self, message: AIMessage) -> Iterator[ToolStarted]:
        for call in message.tool_calls:
            call_id = str(call["id"])
            if call_id in self._started or self._skips(str(call["name"])):
                continue
            self._started.add(call_id)
            yield ToolStarted(
                tool_call_id=call_id,
                tool=self._catalog.contract_name(call["name"]),
                summary=self._catalog.summarize(call["name"], call["args"]),
                args=call["args"],
            )

    def _finished_event(self, message: ToolMessage) -> ToolFinished | None:
        call_id = str(message.tool_call_id)
        if call_id in self._finished:
            return None
        self._finished.add(call_id)
        result = ToolResult.of(message.artifact)
        failed = message.status == "error" or (result is not None and result.failed)
        return ToolFinished(
            tool_call_id=call_id,
            status=ToolStatus.ERROR if failed else ToolStatus.SUCCESS,
            summary=_UUID.sub("", str(message.content))[:SUMMARY_CHARS],
            url=result.url if result is not None else None,
        )


def _text(message: object) -> str:
    if not isinstance(message, AIMessageChunk):
        return ""
    if isinstance(message.content, str):
        return message.content
    return "".join(part for part in message.content if isinstance(part, str))
