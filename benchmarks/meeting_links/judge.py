"""Claude 구독(Sonnet)으로 연결을 채점합니다. 판정 모델(Codex)과 계열이 다릅니다."""

import asyncio
import json
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, query

from benchmarks.meeting_links.cache import JsonCache, fingerprint
from benchmarks.meeting_links.data import Meeting

__all__ = ["GRADES", "judge_links"]

GRADES = ("꼭 봐야 함", "쓸모 있는 맥락", "잡음", "틀림")
_FATES = ("대체", "취소", "완료", "해결", "승계", "의존", "보강", "재언급", "연결 없음")
_PROMPT = (Path(__file__).parent / "prompts" / "judge.md").read_text("utf-8")
_PER_CALL = 16
_LINES = 4
_CHARS = 260


async def judge_links(
    links: Sequence[Mapping[str, Any]],
    meetings: Mapping[str, Meeting],
    gate: asyncio.Semaphore,
    model: str = "sonnet",
) -> dict[str, dict[str, str]]:
    """`key` 마다 등급·맞는 관계·이유를 돌려줍니다. 실패한 묶음의 키는 빠집니다."""
    cache = JsonCache("judge")
    signature = {link["key"]: _signature(link, model) for link in links}
    out: dict[str, dict[str, str]] = {
        link["key"]: cache.get(signature[link["key"]])
        for link in links
        if cache.get(signature[link["key"]])
    }
    misses = [link for link in links if link["key"] not in out]
    batches = [misses[i : i + _PER_CALL] for i in range(0, len(misses), _PER_CALL)]
    for got in await asyncio.gather(*(_judge(b, meetings, gate, model) for b in batches)):
        out.update(got)
        for key, value in got.items():
            cache.put(signature[key], value)
    return out


def _signature(link: Mapping[str, Any], model: str) -> str:
    """같은 연결·같은 근거·같은 판정 프롬프트면 같은 등급을 재사용합니다."""
    return fingerprint(
        model,
        _PROMPT,
        link["text"],
        link["evidence"],
        link["past_text"],
        link["past_evidence"],
        link["fate"],
        link["kind"],
        link["past_kind"],
        link["meeting"],
        link["past_meeting"],
    )


async def _judge(
    batch: Sequence[Mapping[str, Any]],
    meetings: Mapping[str, Meeting],
    gate: asyncio.Semaphore,
    model: str,
) -> dict[str, dict[str, str]]:
    labels = {f"L{i}": link for i, link in enumerate(batch, start=1)}
    lines = []
    for lab, link in labels.items():
        lines.append(f"{lab} 연결: 이번 항목이 지난 항목을 「{link['fate']}」")
        lines.append(f"  이번 회의 항목 ({link['kind']}) {link['text']}")
        lines += [f"    {s}" for s in _evidence(meetings[link["meeting"]], link["evidence"])]
        lines.append(
            f"  지난 회의 항목 ({link['past_kind']}, {link['past_date']}) {link['past_text']}"
        )
        lines += [
            f"    {s}" for s in _evidence(meetings[link["past_meeting"]], link["past_evidence"])
        ]
    schema = {
        "type": "object",
        "properties": {
            "grades": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "l": {"type": "string", "enum": list(labels)},
                        "grade": {"type": "string", "enum": list(GRADES)},
                        "correct": {"type": "string", "enum": list(_FATES)},
                        "reason": {"type": "string"},
                    },
                    "required": ["l", "grade", "correct", "reason"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["grades"],
        "additionalProperties": False,
    }
    options = ClaudeAgentOptions(
        model=model,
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
                structured = None
                async for message in query(prompt="\n".join(lines), options=options):
                    if isinstance(message, ResultMessage):
                        structured = message.structured_output or _parse(message.result)
                if structured:
                    return {
                        labels[g["l"]]["key"]: {
                            "grade": g["grade"],
                            "correct": g["correct"],
                            "reason": g["reason"],
                        }
                        for g in structured["grades"]
                        if g["l"] in labels
                    }
            except Exception:  # noqa: BLE001 - 묶음 하나만 잃고 다음 시도로 갑니다
                pass
            await asyncio.sleep(15 * (attempt + 1))
    return {}


def _parse(text: str | None) -> Any:
    try:
        return json.loads(text or "")
    except json.JSONDecodeError:
        return None


def _evidence(meeting: Meeting, sequences: Sequence[int]) -> list[str]:
    text = {u.sequence: u for u in meeting.inputs.utterances}
    return [
        f"#{s} {text[s].speaker or '?'}: {text[s].text[:_CHARS]}"
        for s in list(sequences)[:_LINES]
        if s in text
    ]
