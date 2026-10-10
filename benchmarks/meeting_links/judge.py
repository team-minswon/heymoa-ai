"""Claude 구독(Sonnet)으로 연결을 채점합니다. 판정 모델(Codex)과 계열이 다릅니다."""

import asyncio
import json
import os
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
def _judge_prompt() -> str:
    """판정자 프롬프트입니다. `MEETING_LINKS_JUDGE=v3` 이면 관계 정의를 `relations.md` 에서 함께 씁니다."""
    prompts = Path(__file__).parent / "prompts"
    if os.environ.get("MEETING_LINKS_JUDGE") != "v3":
        return (prompts / "judge.md").read_text("utf-8")
    relations = (prompts / "relations.md").read_text("utf-8").strip()
    return (prompts / "judge-v3.md").read_text("utf-8").replace("{relations}", relations)


_PROMPT = _judge_prompt()
_PER_CALL = 16
_LINES = 4
_CHARS = 260


async def judge_links(
    links: Sequence[Mapping[str, Any]],
    meetings: Mapping[str, Meeting],
    gate: asyncio.Semaphore,
    model: str = "sonnet",
    salt: str = "",
) -> dict[str, dict[str, str]]:
    """`key` 마다 등급·맞는 관계·이유를 돌려줍니다. 실패한 묶음의 키는 빠집니다."""
    cache = JsonCache("judge")
    signature = {link["key"]: _signature(link, model) + salt for link in links}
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
                        "reason": {"type": "string"},
                        "same_work": {"type": "string", "enum": ["예", "아니오"]},
                        "correct": {"type": "string", "enum": list(_FATES)},
                        "grade": {"type": "string", "enum": list(GRADES)},
                    },
                    "required": ["l", "reason", "same_work", "correct", "grade"],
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
                            "same_work": g["same_work"],
                            "reason": g["reason"],
                        }
                        for g in structured["grades"]
                        if g["l"] in labels
                    }
            except Exception:  # noqa: BLE001 - 묶음 하나만 잃고 다음 시도로 갑니다
                pass
            await asyncio.sleep(15 * (attempt + 1))
    return {}


async def ask_sonnet(system: str, human: str, schema: dict[str, Any], model: str = "sonnet") -> Any:
    """판정자에게 구조화된 답 하나를 묻습니다. 세 번 실패하면 None 입니다."""
    options = ClaudeAgentOptions(
        model=model,
        system_prompt=system,
        tools=[],
        allowed_tools=[],
        max_turns=4,
        setting_sources=[],
        cwd=tempfile.gettempdir(),
        output_format={"type": "json_schema", "schema": schema},
    )
    for attempt in range(3):
        try:
            async for message in query(prompt=human, options=options):
                if isinstance(message, ResultMessage):
                    structured = message.structured_output or _parse(message.result)
                    if structured:
                        return structured
        except Exception:  # noqa: BLE001, S110 - 다음 시도로 갑니다
            pass
        await asyncio.sleep(15 * (attempt + 1))
    return None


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


async def judge_links_majority(
    links: Sequence[Mapping[str, Any]],
    meetings: Mapping[str, Meeting],
    gate: asyncio.Semaphore,
    votes: int = 3,
    salt: str = "",
) -> dict[str, dict[str, str]]:
    """판정자 v3: 순서를 바꿔 `votes` 번 채점하고 다수결합니다. 틀림은 모델 등급이 아니라 코드가 정합니다.

    한 번의 판정에서 「같은 일이 아님」이거나 「맞는 관계 ≠ 낸 관계」면 그 표는 틀림입니다. 틀림 표가
    과반이면 틀림이고, 아니면 틀림이 아닌 표들의 등급 중 가장 많은 것입니다(10-07 판정자 일관성 51%).
    """
    import random
    from collections import Counter

    rounds = []
    for vote in range(votes):
        order = list(links)
        random.Random(f"{salt}:{vote}").shuffle(order)
        rounds.append(
            await judge_links(order, meetings, gate, salt=f"{salt}#v{vote}" if vote else salt)
        )
    fate_of = {link["key"]: link["fate"] for link in links}
    out: dict[str, dict[str, str]] = {}
    for key, fate in fate_of.items():
        ballots = [r[key] for r in rounds if key in r]
        if not ballots:
            continue
        wrong = [b["same_work"] == "아니오" or b["correct"] != fate for b in ballots]
        majority_wrong = sum(wrong) * 2 > len(ballots)
        kept = [
            b["grade"]
            for b, w in zip(ballots, wrong, strict=True)
            if not w and b["grade"] != "틀림"
        ]
        grade = "틀림" if majority_wrong or not kept else Counter(kept).most_common(1)[0][0]
        same_work = Counter(b["same_work"] for b in ballots).most_common(1)[0][0]
        correct = Counter(b["correct"] for b in ballots).most_common(1)[0][0]
        out[key] = {
            "grade": grade,
            "same_work": same_work,
            "correct": correct,
            "votes": f"{sum(wrong)}/{len(ballots)} 틀림",
            "reason": ballots[0]["reason"],
        }
    return out
