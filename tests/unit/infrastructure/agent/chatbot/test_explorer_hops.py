"""탐색 하나가 한 걸음 도구를 이어 타는 횟수에 상한이 걸리나. 넘은 걸음은 실행하지 않고 보고하라고 답합니다."""

from dataclasses import replace
from typing import Any

from langchain_core.messages import AIMessage, ToolMessage

from heymoa.infrastructure.agent.chatbot.explorers.tools import HOP_DEPTH
from tests.doubles.chat_models import ScriptedModel
from tests.unit.infrastructure.agent.chatbot.test_explorers import (
    POLICIES,
    _call,
    _orchestrator,
    _report,
    _runner,
    _turn,
)


def _hop(minute: int) -> AIMessage:
    args = {"note": "N1", "at": f"{minute:02d}:00", "looking_for": "제출일"}
    return AIMessage("", tool_calls=[_call("transcript_hop", args, f"h{minute}")])


def _limited(depth: int) -> Any:
    explorers = dict(POLICIES.chat.explorers)
    explorers["meetings"] = explorers["meetings"].model_copy(update={"max_hop_depth": depth})
    return replace(POLICIES, chat=POLICIES.chat.model_copy(update={"explorers": explorers}))


async def test_최대_깊이를_넘은_걸음은_실행하지_않고_보고하라고_답한다() -> None:
    explorer = ScriptedModel(replies=[_hop(1), _hop(2), _hop(3), _report(call_id="r1")])
    await _turn(
        _runner({"chat/note": _orchestrator(), "explorers/meetings": explorer}, _limited(2))
    )

    answers = [m for m in explorer.prompts[3] if isinstance(m, ToolMessage)]
    assert [HOP_DEPTH in str(each.content) for each in answers] == [False, False, True]
