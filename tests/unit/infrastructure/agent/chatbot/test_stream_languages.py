"""영어 스트림의 번호 이름·카드 실패·계획 상태를 확인합니다."""

from typing import Any

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from heymoa.application.dto.turn_events import ThinkingDelta, ToolFinished
from heymoa.application.services.chat.chat_references import ChatReferences
from heymoa.infrastructure.agent.chatbot.graph_state import MESSAGES, PLAN
from heymoa.infrastructure.agent.chatbot.stream import events as event_module
from heymoa.infrastructure.agent.chatbot.stream.events import GraphEvents
from heymoa.infrastructure.agent.chatbot.stream.wording import rename_reference_numbers
from heymoa.infrastructure.tools import default_catalog
from tests.factories.policies import RENDERING
from tests.unit.infrastructure.tools.test_card_languages import ENGLISH


def _events(references: ChatReferences | None = None, **kwargs: Any) -> GraphEvents:
    return GraphEvents(
        default_catalog(RENDERING, phrases=ENGLISH),
        lambda _: False,
        references or ChatReferences(),
        answers=frozenset({"answer"}),
        hold_chars=100,
        kinds={prefix: ENGLISH[f"code/chat/kind/{prefix}"] for prefix in "NPKRED"},
        **kwargs,
    )


def test_이름_없는_번호를_영어_종류로_바꾸고_기존_기본값을_유지합니다() -> None:
    refs = ChatReferences()
    refs.notes.label_of("meeting")
    assert (
        rename_reference_numbers("N1", refs, kinds={"N": "Meeting"}),
        rename_reference_numbers("N1", refs),
    ) == ("Meeting", "회의")


def test_영어_진행_줄은_한국어_내부_용어를_세지_않습니다(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(_: str) -> int:
        raise AssertionError("영어에서 한국어 용어를 세었습니다")

    monkeypatch.setattr(event_module, "count_internal_terms", forbidden)
    refs = ChatReferences()
    refs.notes.label_of("meeting")
    seen: list[tuple[int, int]] = []
    events = _events(
        refs, narrates=frozenset({"provider"}), report_wording=lambda n, t: seen.append((n, t))
    )
    message = AIMessage(
        content="Read N1.", tool_calls=[{"name": "meeting_summary", "id": "c", "args": {}}]
    )
    found = list(events.translate_event("updates", (), {"provider": {MESSAGES: [message]}}))
    assert ([event.text for event in found if isinstance(event, ThinkingDelta)], seen) == (
        ["Read Meeting.\n"],
        [(1, 0)],
    )


def test_영어_도구_실패_카드에_한국어_기본값이_새지_않습니다() -> None:
    events = _events()
    message = AIMessage(
        content="", tool_calls=[{"name": "github_create_issue", "id": "c", "args": {}}]
    )
    list(events.from_updates((), {"answer": {MESSAGES: [message]}}))
    failed = ToolMessage(
        content="내부 오류", tool_call_id="c", name="github_create_issue", status="error"
    )
    found = list(events.from_updates((), {"tools": {MESSAGES: [failed]}}))
    assert [event.summary for event in found if isinstance(event, ToolFinished)] == [
        "Could not run this tool."
    ]


def test_영어_완료_진행_줄에_한국어_상태가_남지_않습니다() -> None:
    events = _events()
    plan = [
        {
            "id": "t",
            "headline": "Review contract",
            "goal": "Review",
            "worker": "meetings",
            "notes": [],
            "depends_on": [],
            "status": "done",
            "finding": "",
        }
    ]
    found = list(events.from_updates((), {"planning": {PLAN: plan}}))
    assert [event.text for event in found if isinstance(event, ThinkingDelta)] == [
        "1. Done — Review contract\n"
    ]
