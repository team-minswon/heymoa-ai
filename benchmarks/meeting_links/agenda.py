"""안건 간 연결입니다. 명제 연결을 양쪽 명제가 속한 요약 섹션으로 묶고, Claude Sonnet 이 채점합니다.

요약끼리 따로 판정하지 않습니다(10-06 결정). 표시 종류는 그 안 연결 중 가장 강한 것입니다.
"""

import asyncio
import tempfile
from collections import defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, query

from benchmarks.meeting_links.cache import JsonCache, fingerprint
from benchmarks.meeting_links.data import Meeting
from benchmarks.meeting_links.judge import GRADES

__all__ = ["aggregate_agenda_links", "judge_agenda_links"]

_STRENGTH = ("대체", "취소", "완료", "해결", "승계", "의존", "보강", "재언급")
_PROMPT = (Path(__file__).parent / "prompts" / "agenda-judge.md").read_text("utf-8")
_PER_CALL = 12
_MEMBERS = 6


def aggregate_agenda_links(
    links: Sequence[Mapping[str, Any]], meetings: Mapping[str, Meeting]
) -> list[dict[str, Any]]:
    """역할마다 (이번 섹션, 지난 섹션) 쌍으로 묶습니다. 섹션이 없는 회의의 연결은 빠집니다."""
    section_of: dict[str, tuple[str, str]] = {}
    for meeting in meetings.values():
        for index, section in enumerate(meeting.sections):
            for member in section.members:
                section_of[member] = (f"{meeting.inputs.meeting_id}#{index}", section.title)
    grouped: dict[tuple[str, str, str], list[Mapping[str, Any]]] = defaultdict(list)
    for link in links:
        here, there = section_of.get(link["proposal"]), section_of.get(link["past"])
        if link["kept"] and here and there:
            grouped[(link["role"], here[0], there[0])].append(link)
    out = []
    for (role, here_id, there_id), members in grouped.items():
        fate = min((m["fate"] for m in members), key=_STRENGTH.index)
        out.append(
            {
                "role": role,
                "key": f"{here_id}>{there_id}",
                "here": here_id,
                "there": there_id,
                "here_title": section_of[members[0]["proposal"]][1],
                "there_title": section_of[members[0]["past"]][1],
                "fate": fate,
                "links": [m["key"] for m in members],
                "pairs": [(m["text"], m["past_text"], m["fate"]) for m in members[:_MEMBERS]],
            }
        )
    return out


async def judge_agenda_links(
    pairs: Sequence[Mapping[str, Any]], gate: asyncio.Semaphore
) -> dict[str, dict[str, str]]:
    unique = list({p["key"]: p for p in pairs}.values())
    cache = JsonCache("agenda-judge")
    signature = {
        p["key"]: fingerprint(_PROMPT, p["here_title"], p["there_title"], p["fate"], p["pairs"])
        for p in unique
    }
    out: dict[str, dict[str, str]] = {
        p["key"]: cache.get(signature[p["key"]]) for p in unique if cache.get(signature[p["key"]])
    }
    misses = [p for p in unique if p["key"] not in out]
    batches = [misses[i : i + _PER_CALL] for i in range(0, len(misses), _PER_CALL)]
    for got in await asyncio.gather(*(_judge(b, gate) for b in batches)):
        out.update(got)
        for key, value in got.items():
            cache.put(signature[key], value)
    return out


async def _judge(
    batch: Sequence[Mapping[str, Any]], gate: asyncio.Semaphore
) -> dict[str, dict[str, str]]:
    labels = {f"A{i}": p for i, p in enumerate(batch, start=1)}
    lines = []
    for lab, p in labels.items():
        lines.append(
            f"{lab} 이번 안건 「{p['here_title']}」 → 지난 안건 「{p['there_title']}」 ({p['fate']})"
        )
        lines += [f"  - 이번: {a} / 지난: {b} ({f})" for a, b, f in p["pairs"]]
    schema = {
        "type": "object",
        "properties": {
            "grades": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "a": {"type": "string", "enum": list(labels)},
                        "grade": {"type": "string", "enum": list(GRADES)},
                        "reason": {"type": "string"},
                    },
                    "required": ["a", "grade", "reason"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["grades"],
        "additionalProperties": False,
    }
    options = ClaudeAgentOptions(
        model="sonnet",
        system_prompt=_PROMPT,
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
                async for message in query(prompt="\n".join(lines), options=options):
                    if isinstance(message, ResultMessage) and message.structured_output:
                        return {
                            labels[g["a"]]["key"]: {"grade": g["grade"], "reason": g["reason"]}
                            for g in message.structured_output["grades"]
                            if g["a"] in labels
                        }
            except Exception:  # noqa: BLE001, S110 - 묶음 하나만 잃습니다
                pass
            await asyncio.sleep(15 * (attempt + 1))
    return {}
