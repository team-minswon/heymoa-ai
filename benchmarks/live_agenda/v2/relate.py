"""연결 그래프의 관계 노드입니다. 안건 확정 뒤에 돌고, 새 요약마다 관계 종류별 질문과 후보를 묶어 한 번 부릅니다.

질문 형식은 운영 관계 판정(`relations/candidates.build_questions`)과 같습니다. 새 요약이 출발이고, 질문마다 도착 종류에
맞는 후보를 `PER_QUESTION` 개까지 둡니다. 후보 순서는 같은 안건(최근순) → 같은 확정 창 → 검색입니다.
"""

from collections.abc import Sequence
from typing import Any

from benchmarks.live_agenda.v2.candidates import relation_candidates
from benchmarks.live_agenda.v2.models import Codex
from benchmarks.live_agenda.v2.prompts import GROUPS, RELATIONS, prompt

__all__ = ["PER_QUESTION", "relate"]

PER_QUESTION = 6
"""운영 `relations.yml` 의 `max_candidates_per_question` 과 같은 값입니다."""
_TRIES = 2


async def relate(
    model: Codex,
    new: Sequence[Any],
    older: Sequence[Any],
    agenda_of: dict[str, int | None],
    titles: dict[int, str],
    lines: Sequence[tuple[str, str]],
    grouped: bool = False,
) -> tuple[tuple[tuple[str, str, str], ...], dict[str, list[tuple[str, str]]], bool]:
    """(간선, 새 요약 id → [(후보 id, 까닭)], 호출 실패 여부). 물을 것이 없으면 부르지 않습니다.

    `grouped` 면 관계 묶음(`GROUPS`)마다 묻고, 고른 간선의 세부 종류는 출발·도착 종류로 정합니다.
    """
    pool = relation_candidates(new, older, agenda_of)
    kinds = GROUPS if grouped else {name: (name,) for name in RELATIONS}
    questions = _questions(new, pool, {i.id: i for i in [*new, *older]}, kinds)
    asked = {q["source"].id: [] for q in questions}
    for q in questions:
        asked[q["source"].id] += [(c.id, why) for c, why in q["candidates"]]
    if not questions:
        return (), asked, False
    human, qlabels, clabels = _render(questions, agenda_of, titles, lines)
    schema = _schema(list(qlabels), list(clabels))
    out = None
    for _ in range(_TRIES):
        out = await model.ask(prompt("relate_group" if grouped else "relate"), human, schema)
        if out is not None:
            break
    if out is None:
        return (), asked, True
    edges: dict[tuple[str, str, str], None] = {}
    picked: dict[tuple[str, str], int] = {}
    for a in out.get("answers", []):
        question, target = qlabels.get(a["question"]), clabels.get(a["target"])
        if (
            not a.get("holds") or question is None or target is None
        ):  # 성립하지 않는다고 판단한 쌍도 답으로 옵니다
            continue
        if target.id not in {c.id for c, _ in question["candidates"]}:
            continue  # 그 질문의 후보가 아닌 번호는 버립니다
        kind = _member(question["members"], question["source"], target)
        key = (a["question"], kind or "")
        if kind is None or picked.get(key, 0) >= RELATIONS[kind]["max_targets"]:
            continue
        picked[key] = picked.get(key, 0) + 1
        edges[(question["source"].id, kind, target.id)] = None
    return tuple(edges), asked, False


def _questions(
    new: Sequence[Any],
    pool: dict[str, list[tuple[str, str]]],
    by_id: dict[str, Any],
    kinds: dict[str, tuple[str, ...]],
) -> list[dict[str, Any]]:
    out = []
    for item in new:
        for name, members in kinds.items():
            fits = [
                (by_id[c], why)
                for c, why in pool.get(item.id, [])
                if _member(members, item, by_id[c]) is not None
            ]
            if fits:
                out.append(
                    {
                        "source": item,
                        "relation": name,
                        "members": members,
                        "candidates": fits[:PER_QUESTION],
                    }
                )
    return out


def _member(members: Sequence[str], source: Any, target: Any) -> str | None:
    """출발·도착 종류가 맞는 세부 관계입니다. 묶음 안에서는 많아야 하나입니다."""
    for name in members:
        rule = RELATIONS[name]
        if rule.get("same_kind_only") and source.kind != target.kind:
            continue
        if source.kind in rule["sources"] and target.kind in rule["targets"]:
            return name
    return None


def _render(
    questions: list[dict[str, Any]],
    agenda_of: dict[str, int | None],
    titles: dict[int, str],
    lines: Sequence[tuple[str, str]],
) -> tuple[str, dict[str, dict[str, Any]], dict[str, Any]]:
    """새 요약마다 후보를 한 번만 적고, 질문은 그 후보 번호만 가리킵니다. 번호는 새 요약 안에서만 씁니다(P2-C3).

    Returns:
        (입력 문장, 질문 번호 → 질문, 후보 번호 → 후보 요약).
    """
    by_source: dict[str, list[dict[str, Any]]] = {}
    for q in questions:
        by_source.setdefault(q["source"].id, []).append(q)
    rows: list[str] = []
    qlabels: dict[str, dict[str, Any]] = {}
    clabels: dict[str, Any] = {}
    for s, qs in enumerate(by_source.values(), start=1):
        src = qs[0]["source"]
        agenda = titles.get(agenda_of.get(src.id) or -1, "안건 밖")
        rows += [
            "",
            f"P{s} 새 요약 ({src.kind}) {src.content}",
            f"  근거 발화: {_said(src, lines)}",
            f"  안건: {agenda}",
            "  후보:",
        ]
        local: dict[str, str] = {}
        for q in qs:
            for c, _ in q["candidates"]:
                if c.id not in local:
                    local[c.id] = f"P{s}-C{len(local) + 1}"
                    clabels[local[c.id]] = c
                    rows.append(f"    {local[c.id]} ({c.kind}) {c.content} — {_said(c, lines)}")
        rows.append("  질문:")
        for j, q in enumerate(qs, start=1):
            label = f"P{s}-Q{j}"
            qlabels[label] = q
            rows.append(
                f"    {label} {q['relation']}: "
                + ", ".join(local[c.id] for c, _ in q["candidates"])
            )
    return "\n".join(rows).strip(), qlabels, clabels


def _said(item: Any, lines: Sequence[tuple[str, str]]) -> str:
    speaker, text = lines[max(item.lines)]
    return f"[{speaker}] {text[:100]}"


def _schema(questions: list[str], candidates: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "answers": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "question": {"type": "string", "enum": questions},
                        "target": {"type": "string", "enum": candidates},
                        "reason": {"type": "string"},
                        "holds": {"type": "boolean"},
                    },
                    "required": ["question", "target", "reason", "holds"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["answers"],
        "additionalProperties": False,
    }
