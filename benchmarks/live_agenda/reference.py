"""Claude 구독(Sonnet)이 끝난 회의 전체를 보고 긋는 안건·이탈 구간입니다. 실시간 기록자를 채점하는 기준입니다."""

import asyncio
import json
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, query

from benchmarks.live_agenda.assign import Item
from benchmarks.live_agenda.tracker import DRIFT, NONE
from benchmarks.meeting_links.cache import JsonCache, fingerprint

__all__ = ["Reference", "reference_labels"]

_PROMPT = (Path(__file__).parent / "prompts" / "reference.md").read_text("utf-8")


def _schema(labels: Sequence[str]) -> dict[str, Any]:
    return {
        **_BASE,
        "properties": {**_BASE["properties"], "members": _members(labels)},
        "required": [*_BASE["required"], "members"],
    }


def _members(labels: Sequence[str]) -> dict[str, Any]:
    return {
        "type": "array",
        "items": {
            "type": "object",
            "properties": {
                "p": {"type": "string", "enum": list(labels)},
                "agenda": {"type": ["integer", "null"]},
            },
            "required": ["p", "agenda"],
            "additionalProperties": False,
        },
    }


_BASE: dict[str, Any] = {
    "type": "object",
    "properties": {
        "agendas": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "title": {"type": "string"},
                    "planned": {"type": "boolean"},
                },
                "required": ["id", "title", "planned"],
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


@dataclass(frozen=True, slots=True)
class Reference:
    labels: tuple[int, ...]
    """줄마다 안건 번호·`DRIFT`·`NONE`(구간 밖) 입니다."""
    agendas: dict[int, str]
    planned: frozenset[int]
    members: dict[str, int | None]
    """요약마다 안건입니다. 회의 목적과 무관하면 None 입니다."""


async def reference_labels(
    lines: Sequence[tuple[str, str]],
    items: Sequence[Item],
    gate: asyncio.Semaphore,
    vote: int = 0,
    model: str = "sonnet",
) -> Reference | None:
    """세 번 다 실패하면 None 입니다. `vote` 가 다르면 따로 묻습니다(기준 자체의 흔들림을 잴 때)."""
    cache = JsonCache("live-agenda-reference")
    key = fingerprint(
        model, _PROMPT, vote, list(lines), [(i.id, i.content, i.lines) for i in items]
    )
    raw = cache.get(key) or await _ask(lines, items, gate, model)
    if raw is None:
        return None
    cache.put(key, raw)
    labels = [NONE] * len(lines)
    for seg in raw["segments"]:
        for i in range(max(seg["from"], 1), min(seg["to"], len(lines)) + 1):
            labels[i - 1] = DRIFT if seg["agenda"] is None else seg["agenda"]
    labels_of = {f"P{n}": item.id for n, item in enumerate(items, start=1)}
    agendas = {a["id"]: a["title"] for a in raw["agendas"]}
    planned = frozenset(a["id"] for a in raw["agendas"] if a["planned"])
    members: dict[str, int | None] = {item.id: None for item in items}
    for m in raw["members"]:
        if m["p"] in labels_of:
            members[labels_of[m["p"]]] = m["agenda"] if m["agenda"] in agendas else None
    return Reference(tuple(labels), agendas, planned, members)


async def _ask(
    lines: Sequence[tuple[str, str]], items: Sequence[Item], gate: asyncio.Semaphore, model: str
) -> Any:
    text = "\n".join(f"{i} [{s}] {t}" for i, (s, t) in enumerate(lines, start=1))
    listed = "\n".join(
        f"P{n} ({item.kind}) {item.content} — 근거 줄 {', '.join(str(x + 1) for x in sorted(item.lines))}"
        for n, item in enumerate(items, start=1)
    )
    options = ClaudeAgentOptions(
        model=model,
        system_prompt=_PROMPT,
        tools=[],
        allowed_tools=[],
        max_turns=4,
        setting_sources=[],
        cwd=tempfile.gettempdir(),
        output_format={
            "type": "json_schema",
            "schema": _schema([f"P{n}" for n in range(1, len(items) + 1)]),
        },
    )
    async with gate:
        for attempt in range(3):
            try:
                async for message in query(
                    prompt=f"전사 {len(lines)}줄:\n{text}\n\n요약 {len(items)}개:\n{listed}",
                    options=options,
                ):
                    if isinstance(message, ResultMessage):
                        got = message.structured_output or json.loads(message.result or "null")
                        if got and got.get("segments") and "members" in got:
                            return got
            except Exception:  # noqa: BLE001, S110 - 다음 시도로 갑니다
                pass
            await asyncio.sleep(15 * (attempt + 1))
    return None
