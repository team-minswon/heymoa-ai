"""관계 흐름 한 판정 안에서 안건을 만들고 소속(BELONGS_TO)을 정하는 조건입니다.

요약을 마지막 근거 발화 순으로 늘어놓고, 그 발화가 든 배치마다 한 호출로 묻습니다. 실시간 관계 흐름이
적용 성공마다 한 바퀴 도는 것을 흉내 냅니다. 안건 목록은 바퀴를 건너 이어집니다.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from benchmarks.live_agenda.tracker import BATCH_LINES

__all__ = ["Assignment", "Item", "assign"]

PROMPT = (Path(__file__).parent / "prompts" / "assign.md").read_text("utf-8")
_RECENT_MEMBERS = 3
_EVIDENCE_LINES = 2


@dataclass(frozen=True, slots=True)
class Item:
    id: str
    kind: str
    content: str
    lines: tuple[int, ...]
    """근거 발화의 줄 위치(주입 뒤 전사 기준, 0부터)입니다."""


@dataclass(frozen=True, slots=True)
class Assignment:
    members: dict[str, int | None]
    """요약 id → 안건 번호(1부터). 안건 밖이면 None 입니다."""
    agendas: dict[int, str]
    calls: int
    failures: int
    planned: int
    answers: dict[str, dict[str, Any]]
    """읽기용 원래 답입니다(요약 id → 답)."""


def _schema(labels: Sequence[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "answers": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "p": {"type": "string", "enum": list(labels)},
                        "action": {"type": "string", "enum": ["BELONGS_TO", "NEW_AGENDA", "NONE"]},
                        "agenda": {"type": ["integer", "null"]},
                        "title": {"type": ["string", "null"]},
                        "reason": {"type": "string"},
                    },
                    "required": ["p", "action", "agenda", "title", "reason"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["answers"],
        "additionalProperties": False,
    }


async def assign(
    model: Any, items: Sequence[Item], lines: Sequence[tuple[str, str]], planned: Sequence[str] = ()
) -> Assignment:
    """Args:
    planned: 계획 안건 제목입니다. 운영에서는 서버의 사전 안건이 이 자리에 옵니다.
    """
    agendas = dict(enumerate(planned, start=1))
    said: dict[str, dict[str, Any]] = {}
    members: dict[str, int | None] = {}
    rounds: dict[int, list[Item]] = {}
    for item in sorted(items, key=lambda i: max(i.lines)):
        rounds.setdefault(max(item.lines) // BATCH_LINES, []).append(item)
    failures, current = 0, None
    recent: dict[int, list[str]] = {}
    for batch in rounds.values():
        labels = [f"P{i}" for i in range(1, len(batch) + 1)]
        human = _render(
            agendas, len(planned), recent, current, dict(zip(labels, batch, strict=True)), lines
        )
        try:
            out = await model.with_structured_output(_schema(labels)).ainvoke(
                [SystemMessage(PROMPT), HumanMessage(human)]
            )
            answers = {a["p"]: a for a in out["answers"]}
        except Exception:  # noqa: BLE001 - 바퀴 하나만 잃습니다
            failures, answers = failures + 1, {}
        for label, item in zip(labels, batch, strict=True):
            if label in answers:
                said[item.id] = answers[label]
            members[item.id] = _apply(answers.get(label), agendas)
            if members[item.id] is not None:
                current = members[item.id]
                recent.setdefault(current, []).append(item.content)
    return Assignment(members, agendas, len(rounds), failures, len(planned), said)


def _apply(answer: dict[str, Any] | None, agendas: dict[int, str]) -> int | None:
    if answer is None or answer["action"] == "NONE":
        return None
    if answer["action"] == "BELONGS_TO" and answer["agenda"] in agendas:
        return int(answer["agenda"])
    title = (answer["title"] or "").strip()
    if answer["action"] != "NEW_AGENDA" or not title:
        return None
    for number, existing in agendas.items():
        if existing == title:
            return number
    agendas[len(agendas) + 1] = title
    return len(agendas)


def _render(
    agendas: dict[int, str],
    planned: int,
    recent: dict[int, list[str]],
    current: int | None,
    batch: dict[str, Item],
    lines: Sequence[tuple[str, str]],
) -> str:
    out = ["안건 목록:"]
    for number, title in agendas.items():
        notes = [
            n for n, on in (("계획", number <= planned), ("지금 논의 중", number == current)) if on
        ]
        mark = f" ({', '.join(notes)})" if notes else ""
        out.append(f"{number}. {title}{mark}")
        out += [f"    - {c}" for c in recent.get(number, [])[-_RECENT_MEMBERS:]]
    if not agendas:
        out.append("(없음)")
    out += ["", "새 요약:"]
    for label, item in batch.items():
        out.append(f"{label} ({item.kind}) {item.content}")
        for i in sorted(item.lines)[-_EVIDENCE_LINES:]:
            speaker, text = lines[i]
            out.append(f"    근거 [{speaker}] {text}")
    return "\n".join(out)
