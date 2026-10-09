"""관계 흐름 안에서 요약을 핵심 안건에 붙이고, 같은 주제의 요약이 모이면 안건으로 올리는 조건입니다.

요약을 마지막 근거 발화 순으로 늘어놓고, 그 발화가 든 묶음마다 한 호출로 묻습니다. 실시간 관계 흐름이
적용 성공마다 한 바퀴 도는 것을 흉내 냅니다. 안건 목록과 기다리는 요약은 바퀴를 건너 이어집니다.

모델은 붙이기·묶기·기다리기 셋 중 하나만 고르고, 안건으로 올릴지는 코드가 정책으로 정합니다. 묶음이
`promote_min` 개 이상이고 `min_rounds` 바퀴 이상에 걸쳐 있으면 안건이 되고 묶음 전부가 소급해 붙습니다.
`lifespan` 바퀴 동안 묶이지 못한 요약은 기다리는 목록에서 빠져 따로 둔 항목으로 남습니다.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from benchmarks.live_agenda.tracker import BATCH_LINES

__all__ = ["Assignment", "Item", "Promotion", "assign"]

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
class Promotion:
    """안건으로 올리는 정책입니다. 실험마다 바꿔 가며 잽니다."""

    promote_min: int = 3
    min_rounds: int = 2
    lifespan: int = 10


_DEFAULT = Promotion()


@dataclass(frozen=True, slots=True)
class Assignment:
    members: dict[str, int | None]
    """요약 id → 회의가 끝났을 때의 안건 번호(1부터). 따로 둔 항목이면 None 입니다."""
    agendas: dict[int, str]
    calls: int
    failures: int
    planned: int
    answers: dict[str, dict[str, Any]]
    """읽기용 원래 답입니다(요약 id → 답)."""
    latency: dict[str, int]
    """안건에 붙은 요약마다 도착한 바퀴부터 붙은 바퀴까지의 바퀴 수입니다."""


@dataclass
class _State:
    agendas: dict[int, str]
    members: dict[str, int | None] = field(default_factory=dict)
    waiting: dict[str, tuple[Item, int, str | None]] = field(default_factory=dict)
    """기다리는 요약 id → (요약, 도착 바퀴, 묶인 주제)."""
    arrived: dict[str, int] = field(default_factory=dict)
    latency: dict[str, int] = field(default_factory=dict)
    recent: dict[int, list[str]] = field(default_factory=dict)
    current: int | None = None


def _schema(labels: Sequence[str], waiting: Sequence[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "answers": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "p": {"type": "string", "enum": list(labels)},
                        "action": {"type": "string", "enum": ["ATTACH", "GROUP", "WAIT"]},
                        "agenda": {"type": ["integer", "null"]},
                        "with": {
                            "type": "array",
                            "items": {"type": "string", "enum": [*waiting, "-"]},
                        },
                        "title": {"type": ["string", "null"]},
                        "reason": {"type": "string"},
                    },
                    "required": ["p", "action", "agenda", "with", "title", "reason"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["answers"],
        "additionalProperties": False,
    }


async def assign(
    model: Any,
    items: Sequence[Item],
    lines: Sequence[tuple[str, str]],
    planned: Sequence[str] = (),
    policy: Promotion = _DEFAULT,
) -> Assignment:
    """Args:
    planned: 계획 안건 제목입니다. 운영에서는 서버의 사전 안건이 이 자리에 옵니다.
    """
    state = _State(dict(enumerate(planned, start=1)))
    rounds: dict[int, list[Item]] = {}
    for item in sorted(items, key=lambda i: max(i.lines)):
        rounds.setdefault(max(item.lines) // BATCH_LINES, []).append(item)
    failures, said = 0, {}
    for number, batch in enumerate(rounds.values()):
        _expire(state, number, policy.lifespan)
        labels = [f"P{i}" for i in range(1, len(batch) + 1)]
        waiting = {f"U{i}": pid for i, pid in enumerate(state.waiting, start=1)}
        human = _render(state, len(planned), waiting, dict(zip(labels, batch, strict=True)), lines)
        try:
            out = await model.with_structured_output(_schema(labels, list(waiting))).ainvoke(
                [SystemMessage(PROMPT), HumanMessage(human)]
            )
            answers = {a["p"]: a for a in out["answers"]}
        except Exception:  # noqa: BLE001 - 바퀴 하나만 잃습니다
            failures, answers = failures + 1, {}
        for label, item in zip(labels, batch, strict=True):
            state.arrived[item.id] = number
            if label in answers:
                said[item.id] = answers[label]
            _apply(state, item, answers.get(label), waiting, number, policy)
    for pid in state.arrived:
        state.members.setdefault(pid, None)
    return Assignment(
        state.members, state.agendas, len(rounds), failures, len(planned), said, state.latency
    )


def _apply(
    state: _State,
    item: Item,
    answer: dict[str, Any] | None,
    waiting: dict[str, str],
    number: int,
    policy: Promotion,
) -> None:
    if answer and answer["action"] == "ATTACH" and answer["agenda"] in state.agendas:
        _attach(state, item.id, item.content, answer["agenda"], number)
        return
    grouped = bool(answer) and answer["action"] == "GROUP"  # type: ignore[index]
    title = ((answer or {}).get("title") or "").strip() or None
    state.waiting[item.id] = (item, number, title if grouped else None)
    if not grouped or title is None:
        return
    for u in answer["with"]:  # type: ignore[index]
        pid = waiting.get(u)
        if pid in state.waiting:
            got, arrived, _ = state.waiting[pid]
            state.waiting[pid] = (got, arrived, title)
    group = [pid for pid, (_, _, t) in state.waiting.items() if t == title]
    spread = {state.waiting[pid][1] for pid in group}
    if len(group) >= policy.promote_min and len(spread) >= policy.min_rounds:
        agenda = next((k for k, v in state.agendas.items() if v == title), len(state.agendas) + 1)
        state.agendas[agenda] = title
        for pid in group:
            got, _, _ = state.waiting.pop(pid)
            _attach(state, pid, got.content, agenda, number)


def _attach(state: _State, pid: str, content: str, agenda: int, number: int) -> None:
    state.members[pid] = agenda
    state.latency[pid] = number - state.arrived[pid]
    state.recent.setdefault(agenda, []).append(content)
    state.current = agenda


def _expire(state: _State, number: int, lifespan: int) -> None:
    """오래 묶이지 못한 요약은 따로 둔 항목으로 확정하고 목록에서 뺍니다."""
    for pid in [p for p, (_, arrived, _) in state.waiting.items() if number - arrived >= lifespan]:
        state.waiting.pop(pid)
        state.members[pid] = None


def _render(
    state: _State,
    planned: int,
    waiting: dict[str, str],
    batch: dict[str, Item],
    lines: Sequence[tuple[str, str]],
) -> str:
    out = ["안건 목록:"]
    for number, title in state.agendas.items():
        notes = [
            n
            for n, on in (("계획", number <= planned), ("지금 논의 중", number == state.current))
            if on
        ]
        out.append(f"{number}. {title}" + (f" ({', '.join(notes)})" if notes else ""))
        out += [f"    - {c}" for c in state.recent.get(number, [])[-_RECENT_MEMBERS:]]
    if not state.agendas:
        out.append("(없음)")
    out += ["", "기다리는 요약:"]
    for label, pid in waiting.items():
        item, _, title = state.waiting[pid]
        out.append(
            f"{label} ({item.kind}) {item.content}" + (f" — 묶인 주제: {title}" if title else "")
        )
        out += [f"    근거 [{lines[i][0]}] {lines[i][1]}" for i in sorted(item.lines)[-1:]]
    if not waiting:
        out.append("(없음)")
    out += ["", "새 요약:"]
    for label, item in batch.items():
        out.append(f"{label} ({item.kind}) {item.content}")
        for i in sorted(item.lines)[-_EVIDENCE_LINES:]:
            speaker, text = lines[i]
            out.append(f"    근거 [{speaker}] {text}")
    return "\n".join(out)
