"""도구 호출 하나를 화면의 「단계」 카드로 만듭니다."""

import re
from collections.abc import Callable, Iterator

from langchain_core.messages import AIMessage, ToolMessage

from heymoa.application.dto.turn_events import ToolFinished, ToolStarted, ToolStatus
from heymoa.application.policies.chat import WEB_BUNDLE
from heymoa.application.services.chat.chat_references import ChatReferences
from heymoa.infrastructure.rendering.data_tags import strip_tags
from heymoa.infrastructure.tools.catalog import ToolCatalog
from heymoa.infrastructure.tools.result import ToolResult

__all__ = ["SUMMARY_CHARS", "TOOL_FAILED", "ToolCards"]

SUMMARY_CHARS = 200
"""도구 결과 요약의 상한입니다."""

TOOL_FAILED = "이 도구를 실행하지 못했습니다."
"""우리 도구가 만들지 않은 실패에 쓰는 카드 문구입니다."""

_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
"""요약에서 지울 내부 식별자 모양입니다."""


class ToolCards:
    def __init__(
        self, catalog: ToolCatalog, skips: Callable[[str], bool], references: ChatReferences
    ) -> None:
        """Args:
        skips: 카드로 내지 않을 도구 이름을 가립니다.
        references: 이 턴의 번호표입니다. 칩을 회의록 id 로 그리는 데 씁니다.
        """
        self._catalog = catalog
        self._skips = skips
        self._references = references
        self._labels: dict[str, str] = {}
        self._started: set[str] = set()
        self._finished: set[str] = set()

    def expect_result(self, tool_call_id: str) -> None:
        """시작 카드를 다른 스트림이 낸 호출을 알립니다. 결과만 여기서 냅니다."""
        self._started.add(tool_call_id)

    def shows_outcome(self, tool_name: str) -> bool:
        """결론 한 줄(`ToolResult.outcome`)을 카드가 직접 보이는 도구인지 봅니다."""
        return self._catalog.is_write(tool_name)

    def started_events(self, message: AIMessage) -> Iterator[ToolStarted]:
        for call in message.tool_calls:
            call_id = str(call["id"])
            if call_id in self._started or self._skips(str(call["name"])):
                continue
            self._started.add(call_id)
            label = self._catalog.summarize_call(call["name"], call["args"], self._references)
            if label:
                self._labels[call_id] = label
            yield ToolStarted(
                tool_call_id=call_id,
                tool=self._catalog.contract_name(call["name"]),
                summary=label,
                target=self._catalog.target(call["name"], call["args"], self._references),
                args=call["args"],
            )

    def finished_event(self, message: ToolMessage) -> ToolFinished | None:
        """시작을 낸 호출만 끝 사건을 냅니다."""
        call_id = str(message.tool_call_id)
        if call_id not in self._started or call_id in self._finished:
            return None
        self._finished.add(call_id)
        result = ToolResult.from_artifact(message.artifact)
        failed = message.status == "error" or (result is not None and result.failed)
        return ToolFinished(
            tool_call_id=call_id,
            status=ToolStatus.ERROR if failed else ToolStatus.SUCCESS,
            summary=self._card_summary(message, result),
            url=result.url if result is not None else None,
        )

    def _card_summary(self, message: ToolMessage, result: ToolResult | None) -> str | None:
        """카드에 쓸 한 줄을 만듭니다.

        쓰기 도구의 본문은 태그를 걷어 그대로 싣고, 조회 도구의 본문과 거절·예외 본문은 싣지 않습니다.

        Returns:
            쓸 줄이 없으면 None 입니다.
        """
        if result is None and message.status == "error":
            return self._catalog.phrases.get("code/chat/card/tool-failed", TOOL_FAILED)
        if (
            result is not None
            and result.failed
            and "code/chat/card/tool-failed" in self._catalog.phrases
        ):
            return self._catalog.phrases["code/chat/card/tool-failed"]
        if result is not None and result.outcome and self._catalog.is_write(str(message.name)):
            return result.outcome
        if self._catalog.contract_name(str(message.name)) == WEB_BUNDLE:
            return self._counted_label(str(message.tool_call_id), result)
        if not self._catalog.is_write(str(message.name)):
            return None
        return _UUID.sub("", strip_tags(str(message.content)))[:SUMMARY_CHARS]

    def _counted_label(self, call_id: str, result: ToolResult | None) -> str | None:
        """시작이 말한 한 줄에 웹 검색의 출처 수를 더합니다.

        Returns:
            `found` 가 None 이면 None 입니다.
        """
        if result is None or result.found is None:
            return None
        label = self._labels.get(call_id)
        if not label:
            return None
        missed = (
            self._catalog.phrases.get("code/chat/card/missed", " · 못 찾음 {count}").format(
                count=result.missed
            )
            if result.missed
            else ""
        )
        return self._catalog.phrases.get(
            "code/chat/card/found", "{label} · {count}건{missed}"
        ).format(label=label, count=result.found, missed=missed)
