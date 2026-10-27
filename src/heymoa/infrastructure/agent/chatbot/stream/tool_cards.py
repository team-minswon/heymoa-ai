"""도구 호출 하나가 화면의 「단계」 카드로 보이는 모양.

시작과 끝을 짝지어 한 번씩만 냅니다. 스트림 번역(`events.py`)과 갈라 둔 이유는 바뀌는
이유가 다르기 때문입니다 — 이쪽은 사람이 읽을 문구가 바뀔 때, 그쪽은 LangGraph 스트림
모양이 바뀔 때 바뀝니다.
"""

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
"""도구 결과 요약의 상한입니다. 카드 한 줄이고 전문은 모델만 봅니다."""

TOOL_FAILED = "이 도구를 실행하지 못했습니다."
"""우리 도구가 만들지 않은 실패에 쓰는 카드 문구입니다."""

_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
"""요약에서 지웁니다. 사용자에게 보일 자리에 내부 식별자를 싣지 않습니다."""


class ToolCards:
    def __init__(
        self, catalog: ToolCatalog, skips: Callable[[str], bool], references: ChatReferences
    ) -> None:
        """`skips`는 카드로 내지 않을 도구 이름을 가릅니다.

        핸드오프는 도구로 생겼지만 사용자에게는 도구가 아닙니다. 그 안에서 실제로
        불린 것들이 따로 카드로 나갑니다.

        `references` 는 이 턴의 번호표입니다. 모델은 회의록을 번호로 부르는데 칩은 id 로
        그려야 web 이 그 회의록으로 갑니다.
        """
        self._catalog = catalog
        self._skips = skips
        self._references = references
        # 시작이 말한 한 줄. 끝날 때 건수를 붙여 같은 문장을 더 말하게 합니다.
        self._labels: dict[str, str] = {}
        self._started: set[str] = set()
        self._finished: set[str] = set()

    def expect_result(self, tool_call_id: str) -> None:
        """시작 카드를 다른 스트림이 낸 호출입니다. 결과만 여기서 냅니다.

        승인으로 스트림이 갈리면 시작과 끝이 다른 요청에 실립니다. 안 알려주면 짝 없는
        결과로 보고 버려서, 승인까지 받은 도구의 결과가 화면에 안 뜹니다.
        """
        self._started.add(tool_call_id)

    def shows_outcome(self, tool_name: str) -> bool:
        """결론 한 줄(`ToolResult.outcome`)을 카드가 직접 보이는 도구인가. 쓰기 도구는 카드 결과가 그 한 줄이라,
        진행 줄로 한 번 더 세우지 않습니다."""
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
        """시작을 낸 호출만 끝을 냅니다.

        지난 턴의 이력이 부모 업데이트에 다시 실려 와도, 핸드오프처럼 사용자에게
        도구가 아닌 것이 답을 되돌려도 여기서 걸립니다.
        """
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
        """카드에 쓸 한 줄입니다. 없으면 안 만듭니다.

        조회 도구의 본문은 여기 안 실립니다. 모델에게 주려고 쓴 덤프(전사 토막, 회의록
        마크다운)라 사람이 읽을 한 줄이 아닙니다. 무엇을 하는 중인지는 `tool_call_start` 의
        `summarize_call` 이 이미 말했습니다.

        쓰기 도구는 다릅니다. 그쪽 본문은 「APP-1 이슈를 만들었습니다」처럼 처음부터
        사람에게 쓴 문장이라 그대로 싣되, 모델에게 붙인 태그는 걷어 냅니다.

        거절과 예외 본문은 모델에게 다시 시키려고 쓴 문장이라 도구 이름 목록이 들어 있습니다.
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
        """시작이 말한 한 줄에 건수만 더합니다. 웹 검색의 출처 수만 셉니다 — 다른 조회의 건수는
        사람에게 뜻이 없어 단계 줄을 어지럽혔습니다(APP-1057).

        뜻을 안 바꿉니다. 이 값은 끝나는 순간 화면의 그 줄을 대신하므로, 다른 문장을
        쓰면 사용자 눈에는 읽던 글자가 치환됩니다. 「전사 검색」→「전사 검색 · 3건」은
        이어지는 말이고 「전사 검색」→「도구 실행 성공」은 딴말입니다.

        `found` 가 `None` 이면 안 셌다는 뜻이라 아무것도 안 만듭니다 — `0` 과 다릅니다.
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
