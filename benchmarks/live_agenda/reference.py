"""Claude 구독(Sonnet)이 끝난 회의 전체를 보고 긋는 안건·이탈 구간입니다. 실시간 기록자를 채점하는 기준입니다."""

import asyncio
import json
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, query

from benchmarks.live_agenda.tracker import DRIFT, NONE
from benchmarks.meeting_links.cache import JsonCache, fingerprint

__all__ = ["reference_labels"]

_PROMPT = (Path(__file__).parent / "prompts" / "reference.md").read_text("utf-8")
_SCHEMA = {
    "type": "object",
    "properties": {
        "agendas": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "integer"}, "title": {"type": "string"}},
                "required": ["id", "title"],
                "additionalProperties": False,
            },
        },
        "segments": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "from": {"type": "integer"},
                    "to": {"type": "integer"},
                    "agenda": {"type": ["integer", "null"]},
                },
                "required": ["from", "to", "agenda"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["agendas", "segments"],
    "additionalProperties": False,
}


async def reference_labels(
    lines: Sequence[tuple[str, str]], gate: asyncio.Semaphore, model: str = "sonnet"
) -> tuple[tuple[int, ...], dict[int, str]] | None:
    """줄마다 안건 번호·`DRIFT`·`NONE`(구간 밖) 과 안건 제목입니다. 세 번 다 실패하면 None 입니다."""
    cache = JsonCache("live-agenda-reference")
    key = fingerprint(model, _PROMPT, list(lines))
    raw = cache.get(key) or await _ask(lines, gate, model)
    if raw is None:
        return None
    cache.put(key, raw)
    labels = [NONE] * len(lines)
    for seg in raw["segments"]:
        for i in range(max(seg["from"], 1), min(seg["to"], len(lines)) + 1):
            labels[i - 1] = DRIFT if seg["agenda"] is None else seg["agenda"]
    return tuple(labels), {a["id"]: a["title"] for a in raw["agendas"]}


async def _ask(lines: Sequence[tuple[str, str]], gate: asyncio.Semaphore, model: str) -> Any:
    text = "\n".join(f"{i} [{s}] {t}" for i, (s, t) in enumerate(lines, start=1))
    options = ClaudeAgentOptions(
        model=model,
        system_prompt=_PROMPT,
        tools=[],
        allowed_tools=[],
        max_turns=4,
        setting_sources=[],
        cwd=tempfile.gettempdir(),
        output_format={"type": "json_schema", "schema": _SCHEMA},
    )
    async with gate:
        for attempt in range(3):
            try:
                async for message in query(prompt=f"전사 {len(lines)}줄:\n{text}", options=options):
                    if isinstance(message, ResultMessage):
                        got = message.structured_output or json.loads(message.result or "null")
                        if got and got.get("segments"):
                            return got
            except Exception:  # noqa: BLE001, S110 - 다음 시도로 갑니다
                pass
            await asyncio.sleep(15 * (attempt + 1))
    return None
