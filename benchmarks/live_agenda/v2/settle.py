"""회의 뒤 확정입니다. F0 는 전사 + 요약, F1 은 연결 노드 로그 + 접은 상태, F2 는 F1 + 전사입니다."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import tiktoken

from benchmarks.live_agenda.assign import Item
from benchmarks.live_agenda.v2.link import State
from benchmarks.live_agenda.v2.models import Codex
from benchmarks.live_agenda.v2.prompts import GROUPS, RELATIONS, member_of, prompt
from benchmarks.live_agenda.v2.snippet import focus

__all__ = ["Settled", "settle"]

_ENC = tiktoken.get_encoding("o200k_base")


@dataclass(frozen=True, slots=True)
class Settled:
    members: dict[str, int | None]
    agendas: dict[int, str]
    status: dict[int, str]
    failed: bool
    tokens_in: int
    tokens_out: int = 0
    edges: tuple[tuple[str, str, str], ...] = ()
    candidates: dict[str, list[tuple[str, str]]] | None = None
    relate_failed: bool = False
    """관계 노드 호출이 실패했나입니다. 안건 확정은 성공했어도 관계는 다음 확정에서 다시 봅니다."""
    """새 요약 id → [(후보 id, 까닭)]. 관계 후보를 골라 준 확정에만 있습니다."""
    """(출발 요약 id, 관계 종류, 도착 요약 id). 관계를 함께 낸 확정에만 있습니다."""


_TRIES = 3
STOPS = [
    "같은 대상",
    "나란한 대안",
    "반복·찬성",
    "시간 순서",
    "방향 뒤집힘",
    "막연한 할 일",
    "해당 없음",
]
"""관계로 잇지 않는 쌍의 사유입니다(settle_relate.md 「관계로 잇지 않는 쌍」과 같은 목록)."""
_QUOTED = {"settle_relate3", "settle_relate4", "settle_relate5", "settle_relate6", "settle_stance"}
_STANCED = {"settle_stance"}
"""결정이 택한 것과 출발의 영향(유리·불리·무관)을 적게 하고, 관계 종류는 코드가 정하는 지시문입니다."""
_TIMED = {"settle_relate5"}
_REASONED = {"settle_reason", "settle_reason2", "settle_reason_wide"}
"""결정마다 이유를 고르는 지시문입니다(결정 중심). 관계 후보를 결정별 이유 후보로 바꿔 보여 줍니다."""
_MAX_REASONS = 2
_WIDE_REASONS = 4
"""넓게 고르는 1단계의 결정당 이유 후보 수입니다. 2단계 검증이 걸러냅니다."""
_SOURCE_KINDS = {"INSIGHT", "STATUS_REPORT", "ISSUE"}
_UTTERANCE_QUOTES = {"settle_relate4"}
"""인용을 근거 발화와도 대조하는 판입니다. 근거 줄을 나눠 쓰는 요약끼리 미끄러짐이 통과해 relate6 에서 정밀이 떨어졌습니다."""
"""관계 후보 옆에 새 요약 기준 전사 줄 거리(앞·뒤)를 적는 지시문입니다."""
"""판정 칸마다 출발·도착 요약 본문의 앞부분을 옮겨 적게 하는 지시문입니다. 번호가 옆으로 미끄러진 간선을 버립니다."""
_QUOTE_MIN = 6
_STOPS_BY_PROMPT = {
    "settle_relate4": [*[x for x in STOPS if x != "해당 없음"], "반대 근거", "일반론", "해당 없음"],
    "settle_relate5": [*[x for x in STOPS if x != "해당 없음"], "결정 뒤 부연", "해당 없음"],
    "settle_relate2": [x for x in STOPS if x != "방향 뒤집힘"],
}
"""settle_relate2 는 방향을 정의에 맞춰 정하게 해서 「방향 뒤집힘」 사유를 없앴습니다(Codex sol 리뷰: 판단 회피 사유)."""


def _link_schema(
    labels: Sequence[str], grouped: bool = False, analysis: bool = False, stops: Sequence[str] = ()
) -> dict[str, Any]:
    schema = _schema(labels)
    if analysis:  # 판정 순서를 먼저 적고, 관계는 후보 쌍마다 판정 칸 하나로 받습니다
        schema["properties"] = {"analysis": {"type": "string"}, **schema["properties"]}
        schema["required"] = ["analysis", *schema["required"]]
        schema["properties"]["relations"] = {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "source": {"type": "string", "enum": list(labels)},
                    "target": {"type": "string", "enum": list(labels)},
                    "type": {"type": "string", "enum": list(GROUPS)},
                    "stop": {"type": "string", "enum": list(stops or STOPS)},
                    "reason": {"type": "string"},
                    "holds": {"type": "boolean"},
                },
                "required": ["source", "target", "type", "stop", "reason", "holds"],
                "additionalProperties": False,
            },
        }
        schema["required"] = [*schema["required"], "relations"]
        return schema
    item: dict[str, Any] = {
        "source": {"type": "string", "enum": list(labels)},
        "type": {"type": "string", "enum": list(GROUPS if grouped else RELATIONS)},
        "target": {"type": "string", "enum": list(labels)},
    }
    if grouped:  # 판단 근거와 성립 여부를 따로 받습니다. 부정 판단이 간선으로 새지 않게 합니다
        item |= {"reason": {"type": "string"}, "holds": {"type": "boolean"}}
    schema["properties"]["relations"] = {
        "type": "array",
        "items": {
            "type": "object",
            "properties": item,
            "required": list(item),
            "additionalProperties": False,
        },
    }
    schema["required"] = [*schema["required"], "relations"]
    return schema


def _schema(labels: Sequence[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "agendas": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "integer"},
                        "title": {"type": "string"},
                        "status": {"type": "string", "enum": ["DONE", "OPEN"]},
                    },
                    "required": ["id", "title", "status"],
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
    mode: str,
    model: Codex,
    items: Sequence[Item],
    lines: Sequence[tuple[str, str]],
    live: State | None,
    new: Sequence[str] = (),
    candidates: dict[str, list[tuple[str, str]]] | None = None,
    grouped: bool = False,
    variant: str = "",
) -> Settled:
    """`new` 가 있으면 안건 확정과 함께 그 요약들의 관계 간선도 냅니다(연결 호출).

    `candidates` 가 있으면 새 요약마다 그 후보 안에서만 잇게 하고, 후보 밖 간선은 버립니다."""
    order = sorted(items, key=lambda i: max(i.lines))
    labels = [f"P{n}" for n in range(1, len(order) + 1)]
    human = _render(mode, order, lines, live)
    name, schema = ("settle", _schema(labels))
    if new:
        number = {it.id: n for n, it in enumerate(order, start=1)}
        fresh = [f"P{number[p]}" for p in new if p in number]
        human += "\n\n<new_summaries>" + (", ".join(fresh) or "(없음)") + "</new_summaries>"
        at = {it.id: max(it.lines) for it in order}
        if candidates is not None:
            human += (
                "\n<relation_candidates>\n"
                + "\n".join(
                    f"P{number[p]}: "
                    + (
                        ", ".join(
                            f"P{number[c]}" + (_where(at[c], at[p]) if variant in _TIMED else "")
                            for c, _ in (
                                sorted(cs, key=lambda x: at.get(x[0], 0))
                                if variant in _TIMED
                                else cs
                            )  # 시간 축을 쓰는 판은 후보를 시간순으로 보여 줍니다(어느 후보를 부를지는 RRF 가 정함)
                            if c in number
                        )
                        or "(없음)"
                    )
                    for p, cs in candidates.items()
                    if p in number
                )
                + "\n</relation_candidates>"
            )
        name, schema = (
            ("settle_link_group", _link_schema(labels, grouped=True))
            if grouped
            else ("settle_link", _link_schema(labels))
        )
        if variant:
            stops = _STOPS_BY_PROMPT.get(variant, STOPS)
            name, schema = variant, _link_schema(labels, grouped=True, analysis=True, stops=stops)
            if variant in _STANCED:
                cell = schema["properties"]["relations"]["items"]
                cell["properties"] = {
                    **cell["properties"],
                    "chosen": {"type": "string"},
                    "effect": {"type": "string", "enum": ["유리", "불리", "무관"]},
                }
                cell["required"] = list(cell["properties"])
            if variant in _QUOTED:
                cell = schema["properties"]["relations"]["items"]
                quotes = {"source_quote": {"type": "string"}, "target_quote": {"type": "string"}}
                cell["properties"] = {
                    **{k: cell["properties"][k] for k in ("source", "target")},
                    **quotes,
                    **{
                        k: v for k, v in cell["properties"].items() if k not in ("source", "target")
                    },
                }
                cell["required"] = list(cell["properties"])
            human = _as_blocks(human)
        if variant in _REASONED:
            human, schema = _reason_input(human, order, number, candidates or {}, labels, schema)
    tokens = len(_ENC.encode(prompt(name) + human))
    out = None
    for _ in range(
        _TRIES
    ):  # luna 가 안건·소속을 빈 목록으로 돌려주는 일이 잦아(같은 입력 넷 중 둘) 실패로 보고 다시 부릅니다
        out = await model.ask(prompt(name), human, schema)
        if out and out.get(
            "members"
        ):  # 안건이 비어도 소속이 오면 「아직 안건 없음」이라는 정상 답입니다
            break
        out = None
    empty: dict[str, int | None] = {it.id: None for it in order}
    if out is None:
        return Settled(empty, {}, {}, True, tokens, 0, (), candidates)
    agendas = {a["id"]: a["title"] for a in out["agendas"]}
    status = {a["id"]: a["status"] for a in out["agendas"]}
    by_label = dict(zip(labels, order, strict=True))
    members = dict(empty)
    for m in out["members"]:
        if m["p"] in by_label and m["agenda"] in agendas:
            members[by_label[m["p"]].id] = m["agenda"]
    if variant in _REASONED:
        edges = _picked(
            out.get("reasons", []),
            by_label,
            _decision_pool(order, candidates or {}),
            _WIDE_REASONS if variant == "settle_reason_wide" else _MAX_REASONS,
        )
        return Settled(
            members, agendas, status, False, tokens, len(_ENC.encode(str(out))), edges, candidates
        )
    edges = _edges(
        out.get("relations", []),
        by_label,
        set(new),
        grouped,
        lines if variant in _UTTERANCE_QUOTES else (),
    )
    if candidates is not None:
        allowed = {frozenset((p, c)) for p, cs in candidates.items() for c, _ in cs}
        edges = tuple(e for e in edges if frozenset((e[0], e[2])) in allowed)
    return Settled(
        members, agendas, status, False, tokens, len(_ENC.encode(str(out))), edges, candidates
    )


def _edges(
    raw: Sequence[dict[str, Any]],
    by_label: dict[str, Item],
    new: set[str],
    grouped: bool = False,
    lines: Sequence[tuple[str, str]] = (),
) -> tuple[tuple[str, str, str], ...]:
    """정의의 끝점 종류에 맞고 한쪽이 새 요약인 간선만 남깁니다. 틀린 간선은 그 간선만 버립니다.

    묶음으로 받은 간선은 성립한다고 한 것만 남기고, 세부 종류를 출발·도착 종류로 정합니다.
    """
    kept: dict[tuple[str, str, str], None] = {}
    for r in raw:
        src, dst = by_label.get(r["source"]), by_label.get(r["target"])
        if src is None or dst is None or src.id == dst.id:
            continue
        if src.id not in new and dst.id not in new:
            continue
        if "effect" in r:  # 관계 종류는 결정에 대한 영향으로 정합니다
            r = {**r, "type": {"유리": "결정의 이유", "불리": "반박"}.get(r["effect"], "")}
        if grouped:
            ok = r.get("holds") and r.get("stop", "해당 없음") == "해당 없음"
            if "source_quote" in r:
                ok = (
                    ok
                    and _quotes(r["source_quote"], src, lines)
                    and _quotes(r["target_quote"], dst, lines)
                )
            kind = member_of(GROUPS.get(r["type"], ()), src, dst) if ok else None
            if kind is not None:
                kept[(src.id, kind, dst.id)] = None
            continue
        rule = RELATIONS.get(r["type"])
        if rule is None:
            continue
        if rule.get("same_kind_only") and src.kind != dst.kind:
            continue
        if src.kind in rule["sources"] and dst.kind in rule["targets"]:
            kept[(src.id, r["type"], dst.id)] = None
    return tuple(kept)


def _render(
    mode: str, order: Sequence[Item], lines: Sequence[tuple[str, str]], live: State | None
) -> str:
    parts = []
    if mode in ("F0", "F2"):
        parts.append(
            f"전사 {len(lines)}줄:\n"
            + "\n".join(f"{i} [{s}] {t}" for i, (s, t) in enumerate(lines, start=1))
        )
    summaries = []
    for n, it in enumerate(order, start=1):
        speaker, text = lines[max(it.lines)]
        where = ", ".join(str(x + 1) for x in sorted(it.lines))
        summaries.append(
            f"P{n} ({it.kind}) {it.content}"
            if mode == "F1c"
            else f"P{n} ({it.kind}) {it.content} — 인용 "
            + " / ".join(
                f"[{lines[k][0]}] {focus(lines[k][1], it.content)}"
                for k in sorted(it.lines)[-3:]
                if k < len(lines)
            )
            if mode == "F1M"
            else f"P{n} ({it.kind}) {it.content} — 근거 줄 {where} [{speaker}] {text[: 200 if mode == 'F1L' else 100]}"
        )
    parts.append(
        "요약:\n" + "\n".join(summaries)
    )  # 개수를 앞에 두면 요약이 늘 때마다 캐시 앞부분이 깨집니다
    if mode in ("F1", "F1c", "F1L", "F2") and live is not None:
        number = {it.id: n for n, it in enumerate(order, start=1)}
        rows = [
            f"{aid}. {t}{' (완료)' if aid in live.done else ''}" for aid, t in live.agendas.items()
        ]
        attach = [f"P{number[p]} → {a}" for p, a in live.members.items() if p in number]
        waiting = [
            f"P{number[p]}{f' (묶인 주제: {t})' if t else ''}"
            for p, (_, t) in live.waiting.items()
            if p in number
        ]
        edges = [
            f"P{number[a]} -{k}→ P{number[b]}"
            for a, k, b in live.edges
            if a in number and b in number
        ]
        attach += [
            "회의 중 기다리던 요약:",
            *(waiting or ["(없음)"]),
            "회의 중 관계:",
            *(edges or ["(없음)"]),
        ]
        parts.append(
            "회의 중에 정한 안건:\n"
            + ("\n".join(rows) or "(없음)")
            + "\n회의 중 소속:\n"
            + ("\n".join(attach) or "(없음)")
        )
    return "\n\n".join(parts)


def _as_blocks(human: str) -> str:
    """입력을 지시문이 설명하는 이름 붙은 구획으로 바꿉니다. 내용은 그대로이고 비어 있는 옛 연결 노드 칸만 뺍니다."""
    text = (
        human.replace("요약:\n", "SUMMARIES:\n", 1)
        .replace("회의 중에 정한 안건:\n", "PRIOR_AGENDAS:\n", 1)
        .replace("\n회의 중 소속:\n", "\nPRIOR_MEMBERS:\n", 1)
        .replace("\n회의 중 기다리던 요약:\n(없음)", "")
        .replace("\n회의 중 관계:\n(없음)", "")
        .replace("<new_summaries>", "NEW_SUMMARIES: ")
        .replace("</new_summaries>", "")
        .replace("<relation_candidates>\n", "RELATION_CANDIDATES:\n")
        .replace("\n</relation_candidates>", "")
    )
    return text


def _quotes(quote: str, item: Item, lines: Sequence[tuple[str, str]]) -> bool:
    """인용이 그 요약의 본문이나 근거 발화의 일부인가입니다. 띄어쓰기와 말줄임은 보지 않습니다."""
    q = "".join(quote.replace("…", "").split())
    if len(q) < _QUOTE_MIN:
        return False
    head = q[: max(_QUOTE_MIN, len(q) // 2)]
    said = lines[max(item.lines)][1] if lines and max(item.lines) < len(lines) else ""
    return any(head in "".join(t.split()) for t in (item.content, said))


def _where(candidate_line: int, new_line: int) -> str:
    """후보가 새 요약보다 전사에서 몇 줄 앞이나 뒤에 나왔는지입니다."""
    gap = new_line - candidate_line
    return f"(앞 {gap}줄)" if gap >= 0 else f"(뒤 {-gap}줄)"


def _decision_pool(
    order: Sequence[Item], candidates: dict[str, list[tuple[str, str]]]
) -> dict[str, set[str]]:
    """결정 id → 이유 후보 id. 새 결정은 자기 후보 중 근거 종류를, 새 근거는 자기 후보인 결정에 자신을 더합니다."""
    kind = {it.id: it.kind for it in order}
    pool: dict[str, set[str]] = {}
    for p, cs in candidates.items():
        for c, _ in cs:
            if kind.get(p) == "DECISION" and kind.get(c) in _SOURCE_KINDS:
                pool.setdefault(p, set()).add(c)
            elif kind.get(p) in _SOURCE_KINDS and kind.get(c) == "DECISION":
                pool.setdefault(c, set()).add(p)
    return pool


def _reason_input(
    human: str,
    order: Sequence[Item],
    number: dict[str, int],
    candidates: dict[str, list[tuple[str, str]]],
    labels: Sequence[str],
    schema: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    """관계 후보 구획을 결정별 이유 후보 구획(`DECISIONS`)으로 바꾸고, 출력 칸을 `reasons` 로 바꿉니다."""
    head = human.split("\n\nNEW_SUMMARIES:")[0]
    at = {it.id: max(it.lines) for it in order}
    pool = _decision_pool(order, candidates)
    rows = [
        f"P{number[d]}: " + ", ".join(f"P{number[c]}" for c in sorted(cs, key=at.__getitem__))
        for d, cs in sorted(pool.items(), key=lambda x: at[x[0]])
        if d in number
    ]
    human = head + "\n\nDECISIONS:\n" + ("\n".join(rows) or "(없음)")
    props = dict(schema["properties"])
    props.pop("relations", None)
    props["reasons"] = {
        "type": "array",
        "items": {
            "type": "object",
            "properties": {
                "decision": {"type": "string", "enum": list(labels)},
                "picked": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "p": {"type": "string", "enum": list(labels)},
                            "quote": {"type": "string"},
                            "why": {"type": "string"},
                        },
                        "required": ["p", "quote", "why"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["decision", "picked"],
            "additionalProperties": False,
        },
    }
    return human, {**schema, "properties": props, "required": list(props)}


def _picked(
    raw: Sequence[dict[str, Any]],
    by_label: dict[str, Item],
    pool: dict[str, set[str]],
    limit: int = _MAX_REASONS,
) -> tuple[tuple[str, str, str], ...]:
    """결정마다 고른 이유 가운데 그 결정의 후보이고 인용이 맞는 것만 두 개까지 간선으로 둡니다."""
    kept: dict[tuple[str, str, str], None] = {}
    for r in raw:
        decision = by_label.get(r["decision"])
        if decision is None or decision.id not in pool:
            continue
        taken = 0
        for pick in r.get("picked", []):
            src = by_label.get(pick["p"])
            if (
                src is None
                or src.id not in pool[decision.id]
                or not _quotes(pick["quote"], src, ())
            ):
                continue
            kept[(src.id, "SUPPORTS", decision.id)] = None
            taken += 1
            if taken >= limit:
                break
    return tuple(kept)
