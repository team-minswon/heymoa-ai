"""배치마다 활성 안건 상태를 넘기는 실시간 안건 기록자입니다. 회의 하나를 배치 순서대로 돌립니다."""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

__all__ = ["DRIFT", "NONE", "Track", "track"]

PROMPT = (Path(__file__).parent / "prompts" / "tracker.md").read_text("utf-8")
BATCH_LINES = 15
"""운영 배치 게이트(300토큰)에 든 한국어 발화 수에 가깝게 맞춥니다."""
_CONTEXT_LINES = 6
DRIFT = -1
NONE = 0
"""아직 어느 안건도 열리지 않은 회의 첫머리입니다. 이탈로 세지 않습니다."""

_SCHEMA = {
    "type": "object",
    "properties": {
        "transitions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "line": {"type": "integer"},
                    "to": {"type": "string", "enum": ["NEW", "AGENDA", "DRIFT"]},
                    "agenda": {"type": ["integer", "null"]},
                    "title": {"type": ["string", "null"]},
                },
                "required": ["line", "to", "agenda", "title"],
                "additionalProperties": False,
            },
        },
        "closed": {"type": "array", "items": {"type": "integer"}},
    },
    "required": ["transitions", "closed"],
    "additionalProperties": False,
}


@dataclass(frozen=True, slots=True)
class Track:
    labels: tuple[int, ...]
    """줄마다 안건 번호(1부터)·`DRIFT`·`NONE` 입니다."""
    agendas: dict[int, str]
    closed: frozenset[int]
    calls: int
    failures: int


async def track(model: Any, lines: Sequence[tuple[str, str]]) -> Track:
    """배치를 앞에서부터 하나씩 묻고, 답한 전이로 줄마다 상태를 매깁니다. 실패한 배치는 직전 상태를 잇습니다."""
    state, agendas, closed, labels, failures = NONE, {}, set(), [], 0
    bound = model.with_structured_output(_SCHEMA)
    for start in range(0, len(lines), BATCH_LINES):
        batch = lines[start : start + BATCH_LINES]
        human = _render(
            agendas, closed, state, lines[max(0, start - _CONTEXT_LINES) : start], batch
        )
        try:
            out = await bound.ainvoke([SystemMessage(PROMPT), HumanMessage(human)])
        except Exception:  # noqa: BLE001 - 배치 하나만 잃고 상태를 잇습니다
            failures += 1
            out = {"transitions": [], "closed": []}
        changes = _changes(out["transitions"], len(batch), agendas)
        for i in range(1, len(batch) + 1):
            state = changes.get(i, state)
            labels.append(state)
        closed |= {k for k in out["closed"] if k in agendas}
    calls = (len(lines) + BATCH_LINES - 1) // BATCH_LINES
    return Track(tuple(labels), agendas, frozenset(closed), calls, failures)


def _changes(
    transitions: Sequence[dict[str, Any]], size: int, agendas: dict[int, str]
) -> dict[int, int]:
    """줄 번호 → 새 상태. NEW 는 여기서 번호를 받아 목록에 들어갑니다. 없는 안건으로 가는 전이는 버립니다."""
    out: dict[int, int] = {}
    for t in sorted(transitions, key=lambda t: t["line"]):
        line = min(max(t["line"], 1), size)
        if t["to"] == "DRIFT":
            out[line] = DRIFT
        elif t["to"] == "AGENDA" and t["agenda"] in agendas:
            out[line] = t["agenda"]
        elif t["to"] == "NEW" and (t["title"] or "").strip():
            number = len(agendas) + 1
            agendas[number] = t["title"].strip()
            out[line] = number
    return out


def _render(
    agendas: dict[int, str],
    closed: set[int],
    state: int,
    context: Sequence[tuple[str, str]],
    batch: Sequence[tuple[str, str]],
) -> str:
    listed = [f"{k}. {t}{' (마무리됨)' if k in closed else ''}" for k, t in agendas.items()]
    now = {NONE: "아직 열린 안건 없음", DRIFT: "이탈 중"}.get(
        state, f"{state}. {agendas.get(state, '')}"
    )
    return "\n".join(
        [
            "안건 목록:",
            *(listed or ["(없음)"]),
            f"직전 상태: {now}",
            "",
            "앞 맥락 (판정 대상 아님):",
            *([f"  [{s}] {t}" for s, t in context] or ["  (없음)"]),
            "",
            "이번 배치:",
            *(f"{i} [{s}] {t}" for i, (s, t) in enumerate(batch, start=1)),
        ]
    )
