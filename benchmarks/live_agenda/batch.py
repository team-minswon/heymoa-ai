"""회의 뒤 배치 조건입니다. 전사 전체와 모든 요약을 한 호출로 보고 핵심 안건과 소속을 확정합니다.

실시간 결과(안건과 소속)를 넘기면 그것을 출발점으로 고치고, 넘기지 않으면 처음부터 만듭니다.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from benchmarks.live_agenda.assign import Item

__all__ = ["Settled", "settle"]

PROMPT = (Path(__file__).parent / "prompts" / "batch.md").read_text("utf-8")


@dataclass(frozen=True, slots=True)
class Settled:
    members: dict[str, int | None]
    agendas: dict[int, str]
    failed: bool


def _schema(labels: Sequence[str]) -> dict[str, Any]:
    return {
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
            "members": {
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
            },
        },
        "required": ["agendas", "members"],
        "additionalProperties": False,
    }


async def settle(
    model: Any,
    items: Sequence[Item],
    lines: Sequence[tuple[str, str]],
    live: tuple[Mapping[int, str], Mapping[str, int | None]] | None = None,
) -> Settled:
    """Args:
    live: 실시간 (안건, 소속). None 이면 처음부터 만듭니다.
    """
    labels = [f"P{n}" for n in range(1, len(items) + 1)]
    empty = {item.id: None for item in items}
    try:
        out = await model.with_structured_output(_schema(labels)).ainvoke(
            [SystemMessage(PROMPT), HumanMessage(_render(items, lines, live))]
        )
    except Exception:  # noqa: BLE001 - 회의 하나만 잃습니다
        return Settled(empty, {}, True)
    agendas = {a["id"]: a["title"] for a in out["agendas"]}
    by_label = dict(zip(labels, items, strict=True))
    members = dict(empty)
    for m in out["members"]:
        if m["p"] in by_label and m["agenda"] in agendas:
            members[by_label[m["p"]].id] = m["agenda"]
    return Settled(members, agendas, False)


def _render(
    items: Sequence[Item],
    lines: Sequence[tuple[str, str]],
    live: tuple[Mapping[int, str], Mapping[str, int | None]] | None,
) -> str:
    out = [f"전사 {len(lines)}줄:"]
    out += [f"{i} [{s}] {t}" for i, (s, t) in enumerate(lines, start=1)]
    out += ["", f"요약 {len(items)}개:"]
    for n, item in enumerate(items, start=1):
        where = ", ".join(str(x + 1) for x in sorted(item.lines))
        tag = ""
        if live is not None:
            agenda = live[1].get(item.id)
            tag = f" [실시간 안건 {agenda}]" if agenda else " [실시간 안건 없음]"
        out.append(f"P{n} ({item.kind}) {item.content} — 근거 줄 {where}{tag}")
    if live is not None:
        out += ["", "실시간 안건:"]
        out += [f"{k}. {t}" for k, t in live[0].items()] or ["(없음)"]
    return "\n".join(out)
