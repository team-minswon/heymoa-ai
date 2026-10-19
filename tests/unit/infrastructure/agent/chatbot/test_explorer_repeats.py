"""맡은 회의와 같은 응답 안에서도 동일 조회를 반복하지 않습니다."""

from typing import Any

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from tests.doubles.chat_models import ScriptedModel
from tests.unit.infrastructure.agent.chatbot.test_explorers import (
    QUESTION,
    SAID,
    _call,
    _CountingSearch,
    _orchestrator,
    _report,
    _runner,
    _turn,
)


@pytest.mark.parametrize(
    ("assigned", "batches"),
    [
        (False, [[{"queries": ["제출일"], "notes": ["N1"]}] * 2]),
        (True, [[{"queries": ["제출일"]}], [{"queries": ["제출일"]}]]),
        (
            True,
            [
                [
                    {"queries": ["제출일"], "notes": ["N2"]},
                    {"queries": ["제출일"], "notes": ["N1"]},
                ]
            ],
        ),
    ],
)
async def test_같은_실행_범위의_조회는_한번만_읽고_각_호출에_답한다(
    assigned: bool, batches: list[list[dict[str, Any]]]
) -> None:
    search = _CountingSearch()
    delegation = _call(
        "meetings_explore",
        {"question": QUESTION, "goal": "제출일 확인", **({"notes": ["N1"]} if assigned else {})},
        "o1",
    )
    replies = [
        AIMessage(
            "",
            tool_calls=[
                _call("transcripts_search", args, f"e{i}-{j}") for j, args in enumerate(batch)
            ],
        )
        for i, batch in enumerate(batches)
    ]
    explorer = ScriptedModel(replies=[*replies, _report(exhausted=True)])

    await _turn(
        _runner(
            {"chat/base": _orchestrator(delegation), "explorers/meetings": explorer}, search=search
        )
    )

    answers = [m for m in explorer.prompts[-1] if isinstance(m, ToolMessage)]
    expected = [call["id"] for reply in replies for call in reply.tool_calls]
    assert (
        search.asked,
        [answer.tool_call_id for answer in answers],
        SAID in str(answers[0].content),
    ) == (["제출일"], expected, True)


async def test_같은_응답의_서로_다른_질의는_모두_실행한다() -> None:
    search = _CountingSearch()
    calls = [
        _call("transcripts_search", {"queries": [query], "notes": ["N1"]}, f"e{i}")
        for i, query in enumerate(("제출일", "변경 이유"))
    ]
    explorer = ScriptedModel(replies=[AIMessage("", tool_calls=calls), _report(exhausted=True)])

    await _turn(
        _runner({"chat/base": _orchestrator(), "explorers/meetings": explorer}, search=search)
    )

    assert search.asked == ["제출일", "변경 이유"]
