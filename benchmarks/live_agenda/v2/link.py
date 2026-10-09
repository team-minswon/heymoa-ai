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
from benchmarks.live_agenda.v2.windows import batch_of, batches, sentence_cut

__all__ = ["LinkRun", "run_link"]

BATCH_SUMMARIES = 5
BATCH_ROUNDS = 3
"""토큰 묶음(약 300토큰) 하나가 운영 게이트로 약 20초라 3묶음은 약 60초입니다."""
BATCH_SECONDS = 20
_RECENT = 2
_WAITING = 10
_SHORT = 80
RRF_PER_SUMMARY = 6
RRF_CAP = 12
_RRF_K = 60
"""운영 실시간 선별과 같은 RRF 상수입니다."""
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
    rounds: list[tuple[int, list[str], bool]] = field(default_factory=list)
    """스냅숏과 짝인 바퀴 기록 (묶음 번호, 이번에 들어간 요약 id, 호출이 전부 실패했나). 연산은 앞뒤 스냅숏 차이로 복원합니다."""
    bad_attach: list[Any] = field(default_factory=list)
    """없는 안건에 붙이려 한 값입니다(무엇을 안건 번호로 착각하는지 보려고)."""
    dead_rounds: int = 0
    """호출이 전부 실패해 관계와 안건이 함께 빈 바퀴 수입니다. 실패를 성공한 빈 출력으로 세지 않으려고 따로 둡니다."""
    field_failures: dict[str, int] = field(default_factory=dict)
    tokens_in: int = 0
    tokens_out: int = 0
    shared_prefix: int = 0
    """직전 호출과 같은 앞부분(고정부 + 로그) 토큰 수의 합입니다. 캐시 적중의 상한이지 적중이 아닙니다."""
    log_tokens: list[int] = field(default_factory=list)
    batch_index: list[int] = field(default_factory=list)
    """줄 위치 → 토큰 묶음 번호입니다(첫 띠 지연을 묶음으로 셀 때)."""
    system_tokens: int = 0
    """고정부(지시문) 토큰 × 호출 수입니다. 모든 호출이 같은 앞부분이라 캐시를 뺀 비용 추정에 씁니다."""
    seconds: list[float] = field(default_factory=list)
    """호출마다 걸린 시간입니다(구독 대역이라 운영과 같지 않음)."""


async def run_link(
    mode: str,
    model: Codex,
    items: Sequence[Item],
    lines: Sequence[tuple[str, str]],
    policy: Promotion,
) -> LinkRun:
    """`mode` 는 「L1」(한 호출, 검색 맥락) · 「L1-full」(한 호출, 전체 로그) · 「L2」(관계·안건 따로, 검색 맥락).

    검색 맥락은 새 요약마다 RRF 로 고른 앞선 요약 몇 개와 안건 목록·기다리는 요약만 줍니다. 호출당 입력이 회의
    길이와 무관하게 거의 일정하고, 고정부(지시문)만 모든 호출이 공유하는 캐시 앞부분입니다.
    """
    order = sorted(items, key=lambda i: max(i.lines))
    number = {it.id: n for n, it in enumerate(order, start=1)}
    state, run = State(), LinkRun([], State())
    run.batch_index = batch_of(batches(lines))
    spans = batches(lines)
    arrivals: dict[int, list[Item]] = {}
    for it in order:
        arrivals.setdefault(run.batch_index[max(it.lines)], []).append(it)
    log: list[str] = []
    pending: list[Item] = []
    done = 0
    last_round, prev_prefix = 0, ""
    for rnd in range(len(spans)):
        # 그때까지 도착한 요약만 보고 호출 여부를 정합니다
        pending += arrivals.get(rnd, [])
        due = pending and (
            len(pending) >= BATCH_SUMMARIES
            or rnd - last_round >= BATCH_ROUNDS
            or rnd == len(spans) - 1
        )
        if not due:
            continue
        log += [_entry(number[p.id], p, lines) for p in pending]
        _expire(state, rnd, policy.lifespan)
        if mode == "L1-full":
            prefix = (
                "관련 요약(앞선 요약 전부):\n"
                + "\n".join(log[: len(log) - len(pending)])
                + "\n새 요약:\n"
                + "\n".join(log[len(log) - len(pending) :])
            )
        else:
            seen = order[:done]
            picked = _retrieve(pending, seen, lines)
            prefix = "관련 요약(검색으로 고른 앞선 요약):\n" + (
                "\n".join(_entry(number[q.id], q, lines) for q in picked) or "(없음)"
            )
            prefix += "\n새 요약:\n" + "\n".join(_entry(number[q.id], q, lines) for q in pending)
        tail = _tail(state, [number[p.id] for p in pending], number, {q.id: q for q in order})
        round_seconds, failed = 0.0, 0
        for system, schema in _calls(mode):
            human = f"{prefix}\n\n{tail}"
            run.calls += 1
            run.tokens_in += len(_ENC.encode(system + human))
            run.system_tokens += len(_ENC.encode(system))
            run.shared_prefix += _common_tokens(prev_prefix, system + prefix)
            began = time.monotonic()
            out = await model.ask(system, human, schema)
            run.seconds.append(time.monotonic() - began)
            round_seconds += run.seconds[-1]
            if out is None:
                run.parse_failures += 1
                failed += 1
                continue
            run.tokens_out += len(_ENC.encode(str(out)))
            _apply(state, out, pending, order, rnd, policy, run)
        dead = failed == len(_calls(mode))
        run.dead_rounds += dead
        run.rounds.append((rnd, [p.id for p in pending], dead))
        prev_prefix = system + prefix  # 고정부가 L2 에선 둘이지만 회의 로그는 같음
        run.log_tokens.append(len(_ENC.encode(prefix)))
        run.snapshots.append((spans[rnd][1] - 1, copy.deepcopy(state), round_seconds))
        done += len(pending)
        pending, last_round = [], rnd
    run.final = state
    return run


def _retrieve(
    new: Sequence[Item], seen: Sequence[Item], lines: Sequence[tuple[str, str]]
) -> list[Item]:
    """새 요약마다 앞선 요약을 표면 겹침과 최근성 두 순위로 RRF 해 몇 개씩 고르고, 합쳐 상한까지 둡니다.

    실험에서는 의미 축(임베딩) 없이 표면 축만 씁니다 — 운영은 색인의 의미 축이 더해집니다."""
    if not seen:
        return []
    rank_recent = {q.id: r for r, q in enumerate(reversed(seen))}
    scores: dict[str, float] = {}
    for it in new:
        query = _grams(it.content + " " + lines[max(it.lines)][1])
        by_surface = sorted(seen, key=lambda q: -len(query & _grams(q.content)))
        fused = {
            q.id: 1 / (_RRF_K + r) + 1 / (_RRF_K + rank_recent[q.id])
            for r, q in enumerate(by_surface)
        }
        for qid in sorted(fused, key=lambda x: -fused[x])[:RRF_PER_SUMMARY]:
            scores[qid] = max(scores.get(qid, 0.0), fused[qid])
    keep = set(sorted(scores, key=lambda x: -scores[x])[:RRF_CAP])
    return [q for q in seen if q.id in keep]


def _grams(text: str) -> set[str]:
    t = "".join(text.split())
    return {t[i : i + 2] for i in range(len(t) - 1)}


def _entry(n: int, it: Item, lines: Sequence[tuple[str, str]]) -> str:
    speaker, text = lines[max(it.lines)]
    return f"P{n} ({it.kind}) {it.content} — 근거 [{speaker}] {sentence_cut(text)}"


def _tail(state: State, new: Sequence[int], number: dict[str, int], by_id: dict[str, Item]) -> str:
    """코드가 접은 현재 상태입니다. 매번 바뀌므로 맨 뒤에 둡니다. 안건마다 최근 소속 요약 둘의 본문까지 보여 줘
    회의 전체의 줄기를 대신합니다."""
    out = ["현재 안건:"]
    for aid, title in state.agendas.items():
        recent = [p for p, a in state.members.items() if a == aid][-_RECENT:]
        out.append(f"{aid}. {title}{' (완료)' if aid in state.done else ''}")
        out += [f"    - P{number[p]} {by_id[p].content[:_SHORT]}" for p in recent]
    if not state.agendas:
        out.append("(없음)")
    out.append("기다리는 요약:")
    out += [
        f"P{number[p]} {by_id[p].content[:_SHORT]}{f' — 묶인 주제: {t}' if t else ''}"
        for p, (_, t) in list(state.waiting.items())[-_WAITING:]
    ] or ["(없음)"]
    out.append(f"이번 새 요약: {', '.join(f'P{n}' for n in new)}")
    return "\n".join(out)


def _calls(mode: str) -> list[tuple[str, dict[str, Any]]]:
    """스키마는 회의·바퀴와 무관하게 같습니다. 요약 번호는 문자열로 받고 코드가 도착한 것만 받아들입니다 — 번호 목록을
    스키마에 넣으면 회의 전체 요약 수가 미리 드러나고 캐시 앞부분도 회의마다 달라집니다."""
    if mode in ("L1", "L1-full"):
        return [(prompt("link"), _schema(relations=True, agenda=True))]
    return [
        (prompt("link_relations"), _schema(relations=True, agenda=False)),
        (prompt("link_agenda"), _schema(relations=False, agenda=True)),
    ]


def _schema(*, relations: bool, agenda: bool) -> dict[str, Any]:
    item: dict[str, Any] = {"p": {"type": "string"}}
    if relations:
        item["relations"] = {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "source": {"type": "string"},
                    "type": {"type": "string", "enum": list(RELATIONS)},
                    "target": {"type": "string"},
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
                "with": {"type": "array", "items": {"type": "string"}},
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
        if src is not None and src.id not in new_ids and src.id in state.waiting:
            if "agenda" in entry:  # 기다리던 요약의 재판단은 안건만 받습니다
                _agenda(state, src, entry["agenda"], by_label, rnd, policy, run)
            continue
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
            run.bad_attach.append((a.get("agenda"), sorted(state.agendas)))
            state.waiting.setdefault(src.id, (rnd, None))
        return
    title = (a["title"] or "").strip() or None
    first = state.waiting.get(src.id, (rnd, None))[
        0
    ]  # 다시 판단한 대기 요약은 처음 들어온 바퀴를 지킵니다
    state.waiting[src.id] = (first, title if a["action"] == "GROUP" else None)
    if a["action"] != "GROUP" or title is None:
        return
    for label in a["with"]:
        other = by_label.get(label)
        if other and other.id in state.waiting:
            state.waiting[other.id] = (state.waiting[other.id][0], title)
    same = next((k for k, t in state.agendas.items() if t == title), None)
    if same is not None:  # 이미 있는 안건과 같은 주제로 묶었으면 그 안건에 붙입니다
        for p in [p for p, (_, t) in state.waiting.items() if t == title]:
            state.waiting.pop(p)
            state.members[p] = same
        return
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
