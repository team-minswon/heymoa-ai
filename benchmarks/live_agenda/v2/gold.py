"""정답을 만듭니다. Sonnet 기준 세 표와 gpt-6-sol 기준 한 표를 회의 전체로, 재생 시점(앞부분)마다 둘씩 만듭니다.

출력은 캐시합니다. 같은 지시문·같은 입력·같은 표 번호면 다시 부르지 않아 정답이 회차 사이에 고정됩니다.
"""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from benchmarks.live_agenda.assign import Item
from benchmarks.live_agenda.v2.models import Codex, sonnet
from benchmarks.live_agenda.v2.prompts import prompt
from benchmarks.meeting_links.cache import JsonCache, fingerprint

__all__ = ["Ref", "full_refs", "prefix_refs"]

DRIFT = -1
NONE = 0
_CACHE = JsonCache("live-agenda-v2-reference")


@dataclass(frozen=True, slots=True)
class Ref:
    source: str
    """「sonnet-0」 처럼 누가 몇 번째 표로 만들었는지입니다."""
    labels: tuple[int, ...]
    """줄마다 안건 id · DRIFT · NONE(구간 밖)."""
    agendas: dict[int, str]
    status: dict[int, str]
    members: dict[str, int | None]


def _schema(labels: Sequence[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "agendas": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "integer"},
                        "title": {"type": "string"},
                        "status": {"type": "string", "enum": ["DONE", "OPEN"]},
                    },
                    "required": ["id", "title", "status"],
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
                        "kind": {"type": "string", "enum": ["AGENDA", "OUTSIDE", "DRIFT"]},
                        "agenda": {"type": ["integer", "null"]},
                    },
                    "required": ["from", "to", "kind", "agenda"],
                    "additionalProperties": False,
                },
            },
            "members": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "p": {"type": "string", "enum": list(labels) or ["-"]},
                        "agenda": {"type": ["integer", "null"]},
                    },
                    "required": ["p", "agenda"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["agendas", "segments", "members"],
        "additionalProperties": False,
    }


async def full_refs(
    lines: Sequence[tuple[str, str]], items: Sequence[Item], gate: asyncio.Semaphore, sol: Codex
) -> list[Ref | None]:
    """회의 전체 정답 네 표입니다(Sonnet 셋, sol 하나)."""
    jobs = [_one("sonnet", v, lines, items, gate, sol) for v in range(3)]
    return list(await asyncio.gather(*jobs, _one("sol", 0, lines, items, gate, sol)))


async def prefix_refs(
    lines: Sequence[tuple[str, str]],
    items: Sequence[Item],
    upto: int,
    gate: asyncio.Semaphore,
    sol: Codex,
) -> list[Ref | None]:
    """앞부분 `upto` 줄까지만 보고 만든 정답 두 표입니다(Sonnet, sol). 그 뒤 요약은 넣지 않습니다."""
    seen = [i for i in items if max(i.lines) < upto]
    return list(
        await asyncio.gather(
            _one("sonnet", 0, lines[:upto], seen, gate, sol),
            _one("sol", 0, lines[:upto], seen, gate, sol),
        )
    )


async def _one(
    who: str,
    vote: int,
    lines: Sequence[tuple[str, str]],
    items: Sequence[Item],
    gate: asyncio.Semaphore,
    sol: Codex,
) -> Ref | None:
    labels = [f"P{n}" for n in range(1, len(items) + 1)]
    system = prompt("reference")
    human = _render(lines, items)
    key = fingerprint(who, vote, system, human)
    raw = _CACHE.get(key)
    if raw is None:
        schema = _schema(labels)
        raw = await (
            sonnet(system, human, schema, gate)
            if who == "sonnet"
            else sol.ask(system, human, schema)
        )
        if not raw or "members" not in raw:
            return None
        _CACHE.put(key, raw)
    return _to_ref(f"{who}-{vote}", raw, lines, items)


def _render(lines: Sequence[tuple[str, str]], items: Sequence[Item]) -> str:
    body = "\n".join(f"{i} [{s}] {t}" for i, (s, t) in enumerate(lines, start=1))
    listed = "\n".join(
        f"P{n} ({it.kind}) {it.content} — 근거 줄 {', '.join(str(x + 1) for x in sorted(it.lines))}"
        for n, it in enumerate(items, start=1)
    )
    return f"전사 {len(lines)}줄:\n{body}\n\n요약 {len(items)}개:\n{listed or '(없음)'}"


def _to_ref(source: str, raw: Any, lines: Sequence[tuple[str, str]], items: Sequence[Item]) -> Ref:
    agendas = {a["id"]: a["title"] for a in raw["agendas"]}
    status = {a["id"]: a["status"] for a in raw["agendas"]}
    labels = [NONE] * len(lines)
    for seg in raw["segments"]:
        value = {"DRIFT": DRIFT, "OUTSIDE": NONE}.get(
            seg["kind"], seg["agenda"] if seg["agenda"] in agendas else NONE
        )
        for i in range(max(seg["from"], 1), min(seg["to"], len(lines)) + 1):
            labels[i - 1] = value
    by_label = {f"P{n}": it.id for n, it in enumerate(items, start=1)}
    members: dict[str, int | None] = {it.id: None for it in items}
    for m in raw["members"]:
        if m["p"] in by_label:
            members[by_label[m["p"]]] = m["agenda"] if m["agenda"] in agendas else None
    return Ref(source, tuple(labels), agendas, status, members)
