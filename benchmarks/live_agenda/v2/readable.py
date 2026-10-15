"""회차 결과를 사람이 읽는 회의별 덤프로 씁니다. 안건마다 붙은 명제와 그 명제의 정답 안건, 간선마다 두 명제와 판정 등급,
놓친 관계를 나란히 둡니다. 판정은 캐시를 다시 읽고 새로 부르지 않습니다(lean·rescore 가 먼저 판정합니다)."""

import asyncio
import random
from collections.abc import Callable
from pathlib import Path
from typing import Any

from benchmarks.live_agenda.v2 import score
from benchmarks.live_agenda.v2.judge import judge
from benchmarks.live_agenda.v2.link_eval import (
    EDGE_SAMPLE,
    _both,
    labeled_edges,
    labeled_pairs,
    view,
    was_candidate,
)
from benchmarks.live_agenda.v2.models import Codex
from benchmarks.live_agenda.v2.run import _edge_text, _pair_text

__all__ = ["write_readable"]


async def write_readable(
    out: Path, cases: dict[str, Any], got: dict[str, Any], gate: asyncio.Semaphore, sol: Codex
) -> None:
    (out / "readable").mkdir(exist_ok=True)
    lab, instructions = view(got)
    for mid, g in got.items():
        lines, items = cases[mid]
        final = _final(g)
        if final is None:
            continue
        gold, agreed = score.agreed_members(g["refs"], items)
        base = next((r for r in g["refs"] if r is not None), None)
        text = [f"# {mid}", "", "## 안건 ↔ 명제", ""]
        text += _membership(items, final, gold, agreed, base.agendas if base else {})
        edges = sorted(labeled_edges(g, lab))
        if edges:
            text += ["", "## 명제 ↔ 명제", ""]
            text += await _relations(mid, g, lines, items, edges, gate, sol, lab, instructions)
        (out / "readable" / f"{mid}.md").write_text("\n".join(text) + "\n", "utf-8")


def _final(g: dict[str, Any]) -> Any:
    last = None
    for _, _, st in g.get("periodic", []):
        if not st.failed:
            last = st
    return last


def _membership(
    items: list[Any],
    final: Any,
    gold: dict[str, int | None],
    agreed: set[str],
    titles: dict[int, str],
) -> list[str]:
    """예측 안건마다 소속 명제를 시간순으로, 명제마다 정답 안건(합의 안 된 것은 ?)을 붙입니다."""
    order = sorted(items, key=lambda i: max(i.lines))
    rows = []
    for aid, title in [*final.agendas.items(), (None, "(안건 밖)")]:
        members = [i for i in order if final.members.get(i.id) == aid]
        if not members:
            continue
        rows.append(f"### {title}{' (완료)' if final.status.get(aid) == 'DONE' else ''}")
        for i in members:
            g = gold.get(i.id)
            mark = (
                "?"
                if i.id not in agreed
                else (titles.get(g, f"#{g}") if g is not None else "안건 밖")
            )
            rows.append(f"- ({i.kind}) {i.content[:90]}  ⟵ 정답: {mark}")
        rows.append("")
    return rows


async def _relations(
    mid: str,
    g: dict[str, Any],
    lines: list[Any],
    items: list[Any],
    edges: list[tuple[str, str, str]],
    gate: asyncio.Semaphore,
    sol: Codex,
    lab: Callable[[str], str],
    instructions: str,
) -> list[str]:
    by_id = {i.id: i for i in items}
    sample = random.Random(mid).sample(edges, min(EDGE_SAMPLE, len(edges)))  # noqa: S311 - link_eval 과 같은 표본
    judged = await judge(
        "edge",
        [
            {"id": f"{mid}|{s}|{t}|{d}", "text": _edge_text(by_id[s], t, by_id[d], lines)}
            for s, t, d in sample
        ],
        gate,
        sol,
        instructions,
    )
    rows = [f"간선 {len(edges)}개 중 판정 표본 {len(sample)}개", ""]
    for s, t, d in sample:
        grades = "/".join(v["grade"] for v in judged.get(f"{mid}|{s}|{t}|{d}", {}).values()) or "-"
        rows.append(
            f"- [{grades}] {t}: ({by_id[s].kind}) {by_id[s].content[:70]} → ({by_id[d].kind}) {by_id[d].content[:70]}"
        )
    pairs = labeled_pairs(items, mid, lab)
    judged_pairs = await judge(
        "pair",
        [
            {"id": f"{mid}|{a}|{k}|{b}", "text": _pair_text(by_id[a], k, by_id[b], lines)}
            for a, k, b in pairs
        ],
        gate,
        sol,
        instructions,
    )
    have = set(edges)
    missed = [
        (a, k, b)
        for a, k, b in pairs
        if _both(judged_pairs.get(f"{mid}|{a}|{k}|{b}", {}), ("YES",)) and (a, k, b) not in have
    ]
    rows += ["", f"놓친 관계(판정자 둘 다 있다고 본 후보 중) {len(missed)}개", ""]
    reason = {
        "reached": "판단 놓침",
        "search": "탐색 놓침",
        "failed": "확정 실패",
        None: "후보 기록 없음",
    }
    rows += [
        f"- [{reason[was_candidate(g, a, b)]}] {k}: ({by_id[a].kind}) {by_id[a].content[:70]} → ({by_id[b].kind}) {by_id[b].content[:70]}"
        for a, k, b in missed
    ]
    rows += ["", "## 관계 후보 탐색", ""]
    for upto, _, st in g.get("periodic", []):
        for p, cs in (getattr(st, "candidates", None) or {}).items():
            linked = [(t, d) for s, t, d in st.edges if s == p] + [
                (t, s) for s, t, d in st.edges if d == p
            ]
            rows.append(f"- @{upto}줄 ({by_id[p].kind}) {by_id[p].content[:60]}")
            rows += [
                f"  - {'●' if any(o == c for _, o in linked) else '·'} {why} ({by_id[c].kind}) {by_id[c].content[:60]}"
                for c, why in cs
            ]
    return rows
