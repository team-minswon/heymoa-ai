"""판정자 둘(Sonnet, gpt-6-sol)이 출력 항목을 등급으로 매깁니다. 항목은 관계 간선 · 관계 후보 쌍 · 안건 제목 · 이탈 알림.

누가 만든 출력인지는 판정자에게 보이지 않습니다. 같은 항목·같은 지시문이면 캐시에서 다시 씁니다.
"""

import asyncio
from collections.abc import Sequence
from typing import Any

from benchmarks.live_agenda.v2.models import Codex, sonnet
from benchmarks.live_agenda.v2.prompts import RELATIONS, prompt
from benchmarks.meeting_links.cache import JsonCache, fingerprint

__all__ = ["GRADES", "judge"]

GRADES = {
    "edge": ["MUST", "USEFUL", "NOISE", "WRONG"],
    "pair": ["YES", "NO"],
    "title": ["OK", "BAD"],
    "alert": ["DRIFT", "NOT"],
}
_PER_CALL = 20
_CACHE = JsonCache("live-agenda-v2-judge")


async def judge(
    task: str, items: Sequence[dict[str, str]], gate: asyncio.Semaphore, sol: Codex
) -> dict[str, dict[str, dict[str, Any]]]:
    """항목(`id`, `text`)마다 {판정자: {grade, type, reason}} 입니다. 실패한 판정자의 칸은 빠집니다."""
    out: dict[str, dict[str, dict[str, Any]]] = {it["id"]: {} for it in items}
    for who in ("sonnet", "sol"):
        misses = []
        for it in items:
            got = _CACHE.get(fingerprint(who, task, prompt("judge"), it["text"]))
            if got:
                out[it["id"]][who] = got
            else:
                misses.append(it)
        chunks = [misses[i : i + _PER_CALL] for i in range(0, len(misses), _PER_CALL)]
        for chunk, got in zip(
            chunks,
            await asyncio.gather(*(_ask(who, task, c, gate, sol) for c in chunks)),
            strict=True,
        ):
            for it in chunk:
                if it["id"] in got:
                    out[it["id"]][who] = got[it["id"]]
                    _CACHE.put(fingerprint(who, task, prompt("judge"), it["text"]), got[it["id"]])
    return out


async def _ask(
    who: str, task: str, chunk: Sequence[dict[str, str]], gate: asyncio.Semaphore, sol: Codex
) -> dict[str, dict[str, Any]]:
    labels = {f"J{n}": it["id"] for n, it in enumerate(chunk, start=1)}
    schema = {
        "type": "object",
        "properties": {
            "grades": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string", "enum": list(labels)},
                        "grade": {"type": "string", "enum": GRADES[task]},
                        "type": {"type": ["string", "null"], "enum": [*RELATIONS, None]},
                        "reason": {"type": "string"},
                    },
                    "required": ["id", "grade", "type", "reason"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["grades"],
        "additionalProperties": False,
    }
    human = f"판정 대상: {task}\n\n" + "\n\n".join(
        f"{lab}\n{it['text']}" for lab, it in zip(labels, chunk, strict=True)
    )
    raw = await (
        sonnet(prompt("judge"), human, schema, gate)
        if who == "sonnet"
        else sol.ask(prompt("judge"), human, schema)
    )
    if not raw:
        return {}
    return {
        labels[g["id"]]: {"grade": g["grade"], "type": g["type"], "reason": g["reason"]}
        for g in raw.get("grades", [])
        if g.get("id") in labels
    }
