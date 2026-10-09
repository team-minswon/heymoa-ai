"""회의 중 연결 노드입니다. L1 은 관계와 안건을 한 호출로, L2 는 같은 입력으로 둘을 따로 부릅니다.

요약을 마지막 근거 줄 순으로 늘어놓고, 15줄 묶음 단위로 도착시킵니다. 새 요약이 `BATCH_SUMMARIES` 개 쌓이거나
`BATCH_ROUNDS` 묶음이 지나면 한 번 부릅니다. 상태(안건·소속·기다림·간선)는 코드가 접고, 모델에는 덧붙이기만 하는
요약 로그와 꼬리의 현재 상태를 줍니다. 부를 때마다 상태를 찍어 두어 띠를 시점별로 다시 그릴 수 있게 합니다.
"""

import copy
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import tiktoken

from benchmarks.live_agenda.assign import Item, Promotion
from benchmarks.live_agenda.v2.models import Codex
from benchmarks.live_agenda.v2.prompts import RELATIONS, prompt

__all__ = ["LinkRun", "run_link"]

BATCH_LINES = 15
BATCH_SUMMARIES = 5
BATCH_ROUNDS = 4
"""묶음 15줄이 운영에서 약 15초이므로 4묶음은 약 60초입니다."""
_EVIDENCE_CHARS = 100
_ENC = tiktoken.get_encoding("o200k_base")


@dataclass
class State:
    agendas: dict[int, str] = field(default_factory=dict)
    done: set[int] = field(default_factory=set)
    members: dict[str, int] = field(default_factory=dict)
    waiting: dict[str, tuple[int, str | None]] = field(default_factory=dict)
    """기다리는 요약 id → (도착 묶음 번호, 묶인 주제)."""
    edges: list[tuple[str, str, str]] = field(default_factory=list)
    """(출발 요약 id, 관계 종류, 도착 요약 id)."""
    next_id: int = 1


@dataclass
class LinkRun:
    snapshots: list[tuple[int, State, float]]
    """(그 호출까지 도착한 마지막 줄 위치, 호출 직후 상태, 그 바퀴 호출에 걸린 초)."""
    final: State
    calls: int = 0
    parse_failures: int = 0
    field_failures: dict[str, int] = field(default_factory=dict)
    tokens_in: int = 0
    tokens_out: int = 0
    shared_prefix: int = 0
    """직전 호출과 같은 앞부분(고정부 + 로그) 토큰 수의 합입니다. 캐시 적중의 상한이지 적중이 아닙니다."""
    log_tokens: list[int] = field(default_factory=list)
    seconds: list[float] = field(default_factory=list)
    """호출마다 걸린 시간입니다(구독 대역이라 운영과 같지 않음)."""


async def run_link(
    mode: str,
    model: Codex,
    items: Sequence[Item],
    lines: Sequence[tuple[str, str]],
    policy: Promotion,
) -> LinkRun:
    """`mode` 는 「L1」(한 호출) 또는 「L2」(관계·안건 따로)."""
    order = sorted(items, key=lambda i: max(i.lines))
    number = {it.id: n for n, it in enumerate(order, start=1)}
    state, run = State(), LinkRun([], State())
    log: list[str] = []
    pending: list[Item] = []
    last_round, prev_prefix = 0, ""
    for idx, it in enumerate(order):
        rnd = max(it.lines) // BATCH_LINES
        pending.append(it)
        nxt = order[idx + 1] if idx + 1 < len(order) else None
        due = (
            len(pending) >= BATCH_SUMMARIES
            or nxt is None
            or max(nxt.lines) // BATCH_LINES - last_round >= BATCH_ROUNDS
        )
        if not due:
            continue
        log += [_entry(number[p.id], p, lines) for p in pending]
        _expire(state, rnd, policy.lifespan)
        prefix = "\n".join(log)
        tail = _tail(state, [number[p.id] for p in pending], number)
        round_seconds = 0.0
        for system, schema in _calls(mode, len(order), state):
            human = f"회의 로그:\n{prefix}\n\n{tail}"
            run.calls += 1
            run.tokens_in += len(_ENC.encode(system + human))
            run.shared_prefix += _common_tokens(prev_prefix, system + prefix)
            began = time.monotonic()
            out = await model.ask(system, human, schema)
            run.seconds.append(time.monotonic() - began)
            round_seconds += run.seconds[-1]
            if out is None:
                run.parse_failures += 1
                continue
            run.tokens_out += len(_ENC.encode(str(out)))
            _apply(state, out, pending, order, rnd, policy, run)
        prev_prefix = system + prefix  # 고정부가 L2 에선 둘이지만 회의 로그는 같음
        run.log_tokens.append(len(_ENC.encode(prefix)))
        run.snapshots.append(
            (max(max(p.lines) for p in pending), copy.deepcopy(state), round_seconds)
        )
        pending, last_round = [], rnd
    run.final = state
    return run


def _entry(n: int, it: Item, lines: Sequence[tuple[str, str]]) -> str:
    speaker, text = lines[max(it.lines)]
    return f"P{n} ({it.kind}) {it.content} — 근거 [{speaker}] {text[:_EVIDENCE_CHARS]}"


def _tail(state: State, new: Sequence[int], number: dict[str, int]) -> str:
    """코드가 접은 현재 상태입니다. 매번 바뀌므로 로그 뒤에 둡니다."""
    out = ["현재 안건:"]
    for aid, title in state.agendas.items():
        recent = [f"P{number[p]}" for p, a in state.members.items() if a == aid][-3:]
        out.append(
            f"{aid}. {title}{' (완료)' if aid in state.done else ''} — 최근 소속 {', '.join(recent) or '없음'}"
        )
    if not state.agendas:
        out.append("(없음)")
    out.append("기다리는 요약:")
    out += [
        f"P{number[p]}{f' — 묶인 주제: {t}' if t else ''}" for p, (_, t) in state.waiting.items()
    ] or ["(없음)"]
    out.append(f"이번 새 요약: {', '.join(f'P{n}' for n in new)}")
    return "\n".join(out)


def _calls(mode: str, total: int, state: State) -> list[tuple[str, dict[str, Any]]]:
    labels = [f"P{n}" for n in range(1, total + 1)]
    if mode == "L1":
        return [(prompt("link"), _schema(labels, relations=True, agenda=True))]
    return [
        (prompt("link_relations"), _schema(labels, relations=True, agenda=False)),
        (prompt("link_agenda"), _schema(labels, relations=False, agenda=True)),
    ]


def _schema(labels: Sequence[str], *, relations: bool, agenda: bool) -> dict[str, Any]:
    item: dict[str, Any] = {"p": {"type": "string", "enum": list(labels)}}
    if relations:
        item["relations"] = {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "source": {"type": "string", "enum": list(labels)},
                    "type": {"type": "string", "enum": list(RELATIONS)},
                    "target": {"type": "string", "enum": list(labels)},
                    "reason": {"type": "string"},
                },
                "required": ["source", "type", "target", "reason"],
                "additionalProperties": False,
            },
        }
    if agenda:
        item["agenda"] = {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["ATTACH", "GROUP", "WAIT"]},
                "agenda": {"type": ["integer", "null"]},
                "with": {"type": "array", "items": {"type": "string", "enum": list(labels)}},
                "title": {"type": ["string", "null"]},
                "reason": {"type": "string"},
            },
            "required": ["action", "agenda", "with", "title", "reason"],
            "additionalProperties": False,
        }
    props: dict[str, Any] = {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": item,
                "required": list(item),
                "additionalProperties": False,
            },
        }
    }
    if agenda:
        props["agenda_updates"] = {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "agenda": {"type": "integer"},
                    "action": {
                        "type": "string",
                        "enum": ["RENAME", "COMPLETE", "REOPEN", "MERGE", "RETRACT"],
                    },
                    "title": {"type": ["string", "null"]},
                    "into": {"type": ["integer", "null"]},
                    "reason": {"type": "string"},
                },
                "required": ["agenda", "action", "title", "into", "reason"],
                "additionalProperties": False,
            },
        }
    return {
        "type": "object",
        "properties": props,
        "required": list(props),
        "additionalProperties": False,
    }


def _apply(
    state: State,
    out: Any,
    pending: Sequence[Item],
    order: Sequence[Item],
    rnd: int,
    policy: Promotion,
    run: LinkRun,
) -> None:
    """칸마다 따로 검증하고 틀린 칸만 버립니다."""
    by_label = {f"P{n}": it for n, it in enumerate(order, start=1)}
    new_ids = {p.id for p in pending}
    rank = {it.id: n for n, it in enumerate(order)}
    for entry in out.get("items", []):
        src = by_label.get(entry.get("p"))
        if src is None or src.id not in new_ids:
            _fail(run, "item")
            continue
        arrived = {it.id for it in order[: max(rank[p.id] for p in pending) + 1]}
        for e in entry.get("relations", []):
            a, b = by_label.get(e["source"]), by_label.get(e["target"])
            rule = RELATIONS.get(e["type"])
            ok = a is not None and b is not None and rule is not None and a.id != b.id
            ok = ok and src.id in (a.id, b.id) and a.id in arrived and b.id in arrived  # type: ignore[union-attr]
            ok = ok and a.kind in rule["sources"] and b.kind in rule["targets"]  # type: ignore[union-attr,index]
            if ok and (a.id, e["type"], b.id) not in state.edges:  # type: ignore[union-attr]
                state.edges.append((a.id, e["type"], b.id))  # type: ignore[union-attr]
            elif not ok:
                _fail(run, "relation")
        if "agenda" in entry:
            _agenda(state, src, entry["agenda"], by_label, rnd, policy, run)
    for u in out.get("agenda_updates", []):
        _update(state, u, run, rnd)


def _agenda(
    state: State,
    src: Item,
    a: dict[str, Any],
    by_label: dict[str, Item],
    rnd: int,
    policy: Promotion,
    run: LinkRun,
) -> None:
    if a["action"] == "ATTACH":
        if a["agenda"] in state.agendas:
            state.done.discard(a["agenda"])  # 완료 안건이 다시 논의되면 다시 엶
            state.members[src.id] = a["agenda"]
            state.waiting.pop(src.id, None)
        else:
            _fail(run, "attach")
            state.waiting.setdefault(src.id, (rnd, None))
        return
    title = (a["title"] or "").strip() or None
    state.waiting[src.id] = (rnd, title if a["action"] == "GROUP" else None)
    if a["action"] != "GROUP" or title is None:
        return
    for label in a["with"]:
        other = by_label.get(label)
        if other and other.id in state.waiting:
            state.waiting[other.id] = (state.waiting[other.id][0], title)
    group = [p for p, (_, t) in state.waiting.items() if t == title]
    if (
        len(group) >= policy.promote_min
        and len({state.waiting[p][0] for p in group}) >= policy.min_rounds
    ):
        aid = state.next_id
        state.next_id += 1
        state.agendas[aid] = title
        for p in group:
            state.waiting.pop(p)
            state.members[p] = aid


def _update(state: State, u: dict[str, Any], run: LinkRun, rnd: int) -> None:
    aid = u["agenda"]
    if aid not in state.agendas:
        _fail(run, "update")
        return
    if u["action"] == "RENAME" and (u["title"] or "").strip():
        state.agendas[aid] = u["title"].strip()
    elif u["action"] == "COMPLETE":
        state.done.add(aid)
    elif u["action"] == "REOPEN":
        state.done.discard(aid)
    elif u["action"] == "RETRACT":
        for p, a in list(state.members.items()):
            if a == aid:
                state.members.pop(p)
                state.waiting[p] = (rnd, None)  # 대기는 철회한 때부터
        state.agendas.pop(aid)
        state.done.discard(aid)
    elif u["action"] == "MERGE" and u["into"] in state.agendas and u["into"] != aid:
        for p, a in list(state.members.items()):
            if a == aid:
                state.members[p] = u["into"]
        state.agendas.pop(aid)
        state.done.discard(aid)
    else:
        _fail(run, "update")


def _expire(state: State, rnd: int, lifespan: int) -> None:
    for p in [p for p, (arrived, _) in state.waiting.items() if rnd - arrived >= lifespan]:
        state.waiting.pop(p)


def _fail(run: LinkRun, what: str) -> None:
    run.field_failures[what] = run.field_failures.get(what, 0) + 1


def _common_tokens(a: str, b: str) -> int:
    n = 0
    for x, y in zip(a, b, strict=False):
        if x != y:
            break
        n += 1
    return len(_ENC.encode(b[:n]))
