"""연결 호출(주기 확정 + 관계 간선)의 관계 쪽 자입니다. 간선 표본을 판정자 둘이 등급으로 보고, 예측과 독립인 후보 쌍으로
놓친 관계를 셉니다. 호출 지연·토큰은 회차 기록(TRACES)과 확정 결과에서 셉니다."""

import asyncio
import random
import statistics
from typing import Any

from benchmarks.live_agenda.v2 import score
from benchmarks.live_agenda.v2.judge import judge
from benchmarks.live_agenda.v2.models import TRACES, Codex
from benchmarks.live_agenda.v2.report import _edges, _pairs
from benchmarks.live_agenda.v2.run import _edge_text, _pair_text

__all__ = ["relation_lines", "was_candidate"]

EDGE_SAMPLE = 30
"""회의마다 판정에 올리는 간선 수입니다. 회차 사이 표본이 같도록 씨앗을 회의 id 로 고정합니다."""


async def relation_lines(
    cases: dict[str, Any], got: dict[str, Any], gate: asyncio.Semaphore, sol: Codex
) -> str:
    edges = {mid: _all_edges(g) for mid, g in got.items()}
    edge_items, pair_items = [], []
    for mid, (lines, items) in cases.items():
        by_id = {i.id: i for i in items}
        rng = random.Random(mid)  # noqa: S311 - 재현되는 표본
        for s, t, d in rng.sample(sorted(edges[mid]), min(EDGE_SAMPLE, len(edges[mid]))):
            edge_items.append(
                {"id": f"{mid}|{s}|{t}|{d}", "text": _edge_text(by_id[s], t, by_id[d], lines)}
            )
        for a, kind, b in score.candidate_pairs(items, mid):
            pair_items.append(
                {"id": f"{mid}|{a}|{kind}|{b}", "text": _pair_text(by_id[a], kind, by_id[b], lines)}
            )
    judged_edges, judged_pairs = await asyncio.gather(
        judge("edge", edge_items, gate, sol), judge("pair", pair_items, gate, sol)
    )
    positives = [
        it for it in pair_items if _both(judged_pairs.get(it["id"], {}), ("YES",))
    ]  # 있는 관계마다 세기를 매겨 핵심(둘 다 MUST)만 따로 재현을 셉니다
    graded = await judge("edge", [_as_edge(it) for it in positives], gate, sol)
    rows = [
        "",
        "## 관계",
        "",
        "| 회의 | 요약 | 간선 | 판정 | 맞음 | 잡음 | 틀림 | 갈림 | 후보 양성 | 놓침 |",
    ]
    rows.append("|---|---|---|---|---|---|---|---|---|---|")
    tot: dict[str, int] = {}
    for mid, (_, items) in cases.items():
        e = _edges(mid, sorted(edges[mid]), judged_edges)
        p = _pairs(mid, sorted(edges[mid]), items, judged_pairs)
        for k, v in (*e.items(), *p.items()):
            tot[k] = tot.get(k, 0) + v
        rows.append(
            f"| {mid} | {len(items)} | {e['total']} | {e['judged']} | {e['right']} | {e['noise']} | "
            f"{e['wrong']} | {e['unsure']} | {p['positive']} | {p['missed']} |"
        )
    core = [it["id"] for it in positives if _both(graded.get(it["id"], {}), ("MUST",))]
    search_miss = judge_miss = 0
    for it in positives:
        mid, a, _, b = it["id"].split("|")
        if (a, it["id"].split("|")[2], b) in edges[mid]:
            continue
        reached = was_candidate(got[mid], a, b)
        search_miss += reached is False
        judge_miss += reached is True
    have = {f"{mid}|{s}|{t}|{d}" for mid, es in edges.items() for s, t, d in es}
    core_found = sum(1 for c in core if c in have)
    n_items = sum(len(items) for _, items in cases.values())
    judged = max(1, tot["judged"])
    rows += [
        "",
        f"- 간선 {tot['total']}개 · 요약당 {tot['total'] / max(1, n_items):.2f}",
        f"- 맞음 {tot['right'] / judged:.0%} · 잡음 {tot['noise'] / judged:.0%} · "
        f"틀림 {tot['wrong'] / judged:.0%} · 갈림 {tot['unsure'] / judged:.0%} (판정 {tot['judged']}개)",
        f"- 재현(후보 양성 중 잡음) {1 - tot['missed'] / max(1, tot['positive']):.0%} "
        f"({tot['positive'] - tot['missed']}/{tot['positive']})",
        f"- 핵심 재현(판정자 둘 다 MUST 인 관계) {core_found / max(1, len(core)):.0%} ({core_found}/{len(core)})",
        f"- 놓친 관계 중 탐색 놓침(후보에 없었음) {search_miss} · 판단 놓침(후보에 있었는데 안 이음) {judge_miss}",
        *_cost_lines(got),
    ]
    return "\n".join(rows) + "\n"


def _both(j: dict[str, Any], grades: tuple[str, ...]) -> bool:
    return len(j) == 2 and all(v.get("grade") in grades for v in j.values())


def _as_edge(item: dict[str, str]) -> dict[str, str]:
    """후보 쌍 문장을 간선 판정 문장으로 바꿉니다. 같은 끝점·종류라 간선 판정 캐시와도 맞습니다."""
    text = item["text"].replace(" 가 출발 → 도착으로 성립하는가", ": 출발 → 도착", 1)
    return {"id": item["id"], "text": text}


def was_candidate(g: dict[str, Any], a: str, b: str) -> bool | None:
    """어느 확정에서든 한쪽이 새 요약일 때 다른 쪽이 그 후보였나입니다. 후보 기록이 없는 회차면 None."""
    seen = False
    for _, _, st in g.get("periodic", []):
        cands = getattr(st, "candidates", None)
        if cands is None:
            continue
        seen = True
        if b in {c for c, _ in cands.get(a, [])} or a in {c for c, _ in cands.get(b, [])}:
            return True
    return False if seen else None


def _all_edges(g: dict[str, Any]) -> set[tuple[str, str, str]]:
    return {e for _, _, st in g.get("periodic", []) for e in getattr(st, "edges", ())}


def _cost_lines(got: dict[str, Any]) -> list[str]:
    seconds = sorted(
        t["seconds"] for t in TRACES if t.get("step") == "periodic-F1" and "seconds" in t
    )
    calls = [st for g in got.values() for _, _, st in g.get("periodic", [])]
    if not seconds or not calls:
        return []
    p95 = seconds[min(len(seconds) - 1, round(0.95 * (len(seconds) - 1)))]
    return [
        f"- 주기 호출 {len(calls)}번 · 지연 중앙 {statistics.median(seconds):.1f}s · p95 {p95:.1f}s",
        f"- 입력 평균 {statistics.mean(c.tokens_in for c in calls):.0f} · "
        f"출력 평균 {statistics.mean(c.tokens_out for c in calls):.0f} 토큰",
    ]
