"""v2 실험이 부르는 모델 둘입니다. Codex 구독(student·teacher·sol 기준·판정자)과 Claude 구독(Sonnet 기준·판정자)."""

import asyncio
import contextvars
import json
import tempfile
import time
from typing import Any

from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, query
from langchain_core.messages import HumanMessage, SystemMessage

from benchmarks.live_agenda.timed import Timed
from benchmarks.meeting_links.codex import CodexRegistry

__all__ = ["TRACES", "Codex", "sonnet", "step"]

TRACES: list[dict[str, Any]] = []
"""호출마다 {meeting, role, step, seconds, input_chars, output_chars} 입니다. 회의 간 분석 세션의 traces.jsonl 과
같은 모양이라 결론 보드에서 전 과정의 속도·크기를 한 표로 맞댑니다."""
step: contextvars.ContextVar[dict[str, str] | None] = contextvars.ContextVar("step", default=None)

ROLES = {
    "s": ("gpt-6-luna", "low"),
    "sm": ("gpt-6-luna", "medium"),
    "t": ("gpt-6-sol", "medium"),
    "sol": ("gpt-6-sol", "medium"),
}


class Codex:
    """구조화 출력 한 번을 부릅니다. 시간 제한을 넘거나 실패하면 None 입니다."""

    def __init__(self, role: str) -> None:
        self._model = Timed(CodexRegistry(*ROLES[role]).chat_model(None), seconds=420)

    async def ask(self, system: str, human: str, schema: dict[str, Any]) -> Any:
        began, out = time.monotonic(), None
        try:
            out = await self._model.with_structured_output(schema).ainvoke(
                [SystemMessage(system), HumanMessage(human)]
            )
        except Exception:  # noqa: BLE001, S110 - 실패는 부르는 쪽이 셉니다
            pass
        TRACES.append(
            {
                **(step.get() or {}),
                "seconds": round(time.monotonic() - began, 2),
                "input_chars": len(system) + len(human),
                "output_chars": len(json.dumps(out, ensure_ascii=False)) if out else 0,
                "ok": out is not None,
            }
        )
        return out


async def sonnet(system: str, human: str, schema: dict[str, Any], gate: asyncio.Semaphore) -> Any:
    """Sonnet 구조화 출력입니다. 세 번 다 실패하면 None 입니다."""
    options = ClaudeAgentOptions(
        model="sonnet",
        system_prompt=system,
        tools=[],
        allowed_tools=[],
        max_turns=4,
        setting_sources=[],
        cwd=tempfile.gettempdir(),
        output_format={"type": "json_schema", "schema": schema},
    )
    async with gate:
        for attempt in range(3):
            try:
                async for message in query(prompt=human, options=options):
                    if isinstance(message, ResultMessage):
                        got = message.structured_output or json.loads(message.result or "null")
                        if got:
                            return got
            except Exception:  # noqa: BLE001, S110 - 다음 시도
                pass
            await asyncio.sleep(10 * (attempt + 1))
    return None
