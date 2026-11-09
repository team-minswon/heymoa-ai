"""연결 지도 안건 연결의 정답을 두 계열(Codex `gpt-6-sol`·Claude Sonnet 구독)이 따로 고릅니다.

회의 하나의 이번 안건을 한 호출에 묶고, 앞선 회의 안건 전부와 같은 회의의 앞 안건을 후보로 보입니다. 제품의
검색 후보만 보이면 제품이 놓친 줄기를 정답도 놓치므로 후보를 좁히지 않습니다.
"""

import asyncio
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from benchmarks.meeting_links.agenda_map_score import latest
from benchmarks.meeting_links.cache import JsonCache, fingerprint
from benchmarks.meeting_links.codex import CodexRegistry
from benchmarks.meeting_links.judge import ask_sonnet

__all__ = ["judge_meeting"]

_PROMPT = (Path(__file__).parent / "prompts" / "agenda-map-judge.md").read_text("utf-8")
_CODEX_MODEL = "gpt-6-sol"
_MEMBERS = 8
_CHARS = 160
_NONE = "없음"


async def judge_meeting(
    priors: Sequence[Mapping[str, Any]],
    heres: Sequence[Mapping[str, Any]],
    codex: CodexRegistry,
    gates: Mapping[str, asyncio.Semaphore],
) -> dict[str, dict[str, Any]]:
    """이번 안건 key 마다 계열별 `{"same", "previous", "stated", "reason"}` 을 돌려줍니다.

    Args:
        priors: 앞선 회의 안건입니다. `key`·`order`(회의 차수, 안건 순서)·`title`·`lines` 를 갖습니다.
        heres: 이번 회의 안건입니다. 모양은 같고 회의 안 순서대로 놓습니다.

    `previous` 는 고른 같은 줄기 중 가장 늦은 안건으로 다시 정하고, 판정자가 적은 값은 `stated` 에 남깁니다.
    한 계열이 실패하면 그 계열 답이 빠집니다.
    """
    labels = {f"A{i}": p for i, p in enumerate(priors, start=1)} | {
        f"B{i}": h for i, h in enumerate(heres, start=1)
    }
    human = _render(labels, len(heres))
    schema = _schema(list(labels), [f"B{i}" for i in range(1, len(heres) + 1)])
    sonnet, codex_answer = await asyncio.gather(
        _cached("sonnet", human, lambda: _ask_sonnet(human, schema, gates["sonnet"])),
        _cached("codex", human, lambda: _ask_codex(codex, human, schema, gates["codex"])),
    )
    out: dict[str, dict[str, Any]] = {h["key"]: {} for h in heres}
    for judge, answer in (("sonnet", sonnet), ("codex", codex_answer)):
        for item in (answer or {}).get("answers", ()):
            here = labels.get(item["b"])
            if here is None or not item["b"].startswith("B"):
                continue
            out[here["key"]][judge] = _normalise(item, here, labels)
    return out


def _normalise(
    item: Mapping[str, Any], here: Mapping[str, Any], labels: Mapping[str, Mapping[str, Any]]
) -> dict[str, Any]:
    """고를 수 없는 후보(자기 자신·뒤 안건)는 버리고, 적은 바로 앞 단계도 같은 줄기에 넣습니다."""
    chosen = {*item["same"], item["previous"]} - {_NONE}
    same = sorted(
        labels[lab]["key"]
        for lab in chosen
        if lab in labels and tuple(labels[lab]["order"]) < tuple(here["order"])
    )
    order = {p["key"]: tuple(p["order"]) for p in labels.values()}
    stated = labels[item["previous"]]["key"] if item["previous"] in labels else None
    return {
        "same": same,
        "previous": latest(same, order),
        "stated": stated,
        "reason": item["reason"],
    }


def _render(labels: Mapping[str, Mapping[str, Any]], here_count: int) -> str:
    lines = ["# 앞선 안건"]
    for lab, point in labels.items():
        if lab.startswith("B") and lines[-1] != "# 이번 회의 안건":
            lines += ["", "# 이번 회의 안건"]
        meeting, ordinal = point["order"]
        lines.append(f"[{lab}] {meeting}차 회의 · 안건 {ordinal} · {point['title']}")
        lines += [f"  - {text[:_CHARS]}" for text in point["lines"][:_MEMBERS]]
    if not any(lab.startswith("A") for lab in labels):
        lines.insert(1, "(없음)")
    lines += ["", f"이번 회의 안건 B1~B{here_count}에 각각 답합니다."]
    return "\n".join(lines)


def _schema(labels: list[str], heres: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "answers": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "b": {"type": "string", "enum": heres},
                        "same": {"type": "array", "items": {"type": "string", "enum": labels}},
                        "previous": {"type": "string", "enum": [*labels, _NONE]},
                        "reason": {"type": "string"},
                    },
                    "required": ["b", "same", "previous", "reason"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["answers"],
        "additionalProperties": False,
    }


async def _cached(judge: str, human: str, ask: Any) -> Any:
    cache = JsonCache(f"agenda-map-judge-{judge}")
    key = fingerprint(judge, _CODEX_MODEL, _PROMPT, human)
    if (hit := cache.get(key)) is not None:
        return hit
    answer = await ask()
    if answer:
        cache.put(key, answer)
    return answer


async def _ask_sonnet(human: str, schema: dict[str, Any], gate: asyncio.Semaphore) -> Any:
    async with gate:
        return await ask_sonnet(_PROMPT, human, schema)


async def _ask_codex(
    codex: CodexRegistry, human: str, schema: dict[str, Any], gate: asyncio.Semaphore
) -> Any:
    model = codex.chat_model(None).with_structured_output(schema)
    async with gate:
        for attempt in range(3):
            try:
                return await model.ainvoke([SystemMessage(_PROMPT), HumanMessage(human)])
            except Exception:  # noqa: BLE001 - 회의 하나만 잃고 다음 시도로 갑니다
                await asyncio.sleep(15 * (attempt + 1))
    return None
