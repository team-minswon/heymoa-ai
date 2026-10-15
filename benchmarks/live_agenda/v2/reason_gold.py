"""결정의 이유 정답을 만듭니다. 판정자 둘(Sonnet·gpt-6-sol)이 회의 전체를 보고 결정마다 이유를 고르고, 둘이 함께 고른 것이
정답입니다(한쪽만 고른 것은 넓은 정답). 생성·판정과 같은 기준 문장(`reason_criterion.md`)을 씁니다. 캐시라 회차 사이 고정됩니다.
"""

import asyncio
from collections.abc import Sequence
from typing import Any

from benchmarks.live_agenda.assign import Item
from benchmarks.live_agenda.v2.models import Codex, sonnet
from benchmarks.live_agenda.v2.prompts import prompt
from benchmarks.live_agenda.v2.snippet import focus
from benchmarks.meeting_links.cache import JsonCache, fingerprint

__all__ = ["reason_gold"]

_CACHE = JsonCache("live-agenda-v2-reason-gold")
_SOURCES = {"INSIGHT", "STATUS_REPORT", "ISSUE"}


async def reason_gold(
    items: Sequence[Item], lines: Sequence[tuple[str, str]], gate: asyncio.Semaphore, sol: Codex
) -> tuple[set[tuple[str, str]], set[tuple[str, str]]]:
    """(엄격한 정답, 넓은 정답). 원소는 (이유 요약 id, 결정 id) 입니다."""
    order = sorted(items, key=lambda i: max(i.lines))
    labels = {f"P{n}": it for n, it in enumerate(order, start=1)}
    decisions = [lab for lab, it in labels.items() if it.kind == "DECISION"]
    if not decisions:
        return set(), set()
    human = _render(labels, lines, decisions)
    schema = _schema(list(labels), decisions)
    picks = []
    for who in ("sonnet", "sol"):
        key = fingerprint(who, prompt("reason_gold"), human)
        out = _CACHE.get(key)
        if not out:
            out = await (
                sonnet(prompt("reason_gold"), human, schema, gate)
                if who == "sonnet"
                else sol.ask(prompt("reason_gold"), human, schema)
            )
            if out:
                _CACHE.put(key, out)
        picks.append(_pairs(out or {}, labels))
    return picks[0] & picks[1], picks[0] | picks[1]


def _pairs(out: dict[str, Any], labels: dict[str, Item]) -> set[tuple[str, str]]:
    got = set()
    for r in out.get("reasons", []):
        d = labels.get(r["decision"])
        for p in r.get("picked", [])[:3]:
            s = labels.get(p)
            if d is not None and s is not None and s.kind in _SOURCES and d.kind == "DECISION":
                got.add((s.id, d.id))
    return got


def _render(labels: dict[str, Item], lines: Sequence[tuple[str, str]], decisions: list[str]) -> str:
    rows = [
        f"{lab} ({it.kind}) {it.content} — 인용 "
        + " / ".join(
            f"[{lines[k][0]}] {focus(lines[k][1], it.content)}"
            for k in sorted(it.lines)[-3:]
            if k < len(lines)
        )
        for lab, it in labels.items()
    ]
    return "SUMMARIES:\n" + "\n".join(rows) + "\n\nDECISIONS: " + ", ".join(decisions)


def _schema(labels: list[str], decisions: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "reasons": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "decision": {"type": "string", "enum": decisions},
                        "picked": {"type": "array", "items": {"type": "string", "enum": labels}},
                    },
                    "required": ["decision", "picked"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["reasons"],
        "additionalProperties": False,
    }
