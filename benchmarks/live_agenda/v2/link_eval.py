"""연결 호출(주기 확정 + 관계 간선)의 관계 쪽 자입니다. 간선 표본을 판정자 둘이 등급으로 보고, 예측과 독립인 후보 쌍으로
놓친 관계를 셉니다. 호출 지연·토큰은 회차 기록(TRACES)과 확정 결과에서 셉니다."""

import asyncio
import random
import statistics
from collections.abc import Callable
from typing import Any

from benchmarks.live_agenda.v2 import score
from benchmarks.live_agenda.v2.judge import judge
from benchmarks.live_agenda.v2.models import TRACES, Codex
from benchmarks.live_agenda.v2.prompts import group_of
from benchmarks.live_agenda.v2.run import _edge_text, _pair_text

__all__ = ["labeled_edges", "labeled_pairs", "relation_lines", "view", "was_candidate"]

EDGE_SAMPLE = 30
"""회의마다 판정에 올리는 간선 수입니다. 회차 사이 표본이 같도록 씨앗을 회의 id 로 고정합니다."""


async def relation_lines(
    cases: dict[str, Any], got: dict[str, Any], gate: asyncio.Semaphore, sol: Codex
) -> str:
    lab, instructions = view(got)
    edges = {mid: labeled_edges(g, lab) for mid, g in got.items()}
    edge_items, pair_items = [], []
    for mid, (lines, items) in cases.items():
        by_id = {i.id: i for i in items}
        rng = random.Random(mid)  # noqa: S311 - 재현되는 표본
        for s, t, d in rng.sample(sorted(edges[mid]), min(EDGE_SAMPLE, len(edges[mid]))):
            edge_items.append(
                {"id": f"{mid}|{s}|{t}|{d}", "text": _edge_text(by_id[s], t, by_id[d], lines)}
            )
        for a, kind, b in labeled_pairs(items, mid, lab):
            pair_items.append(
                {"id": f"{mid}|{a}|{kind}|{b}", "text": _pair_text(by_id[a], kind, by_id[b], lines)}
            )
    judged_edges, judged_pairs = await asyncio.gather(
        judge("edge", edge_items, gate, sol, instructions),
        judge("pair", pair_items, gate, sol, instructions),
    )
    positives = [
        it for it in pair_items if _both(judged_pairs.get(it["id"], {}), ("YES",))
    ]  # 있는 관계마다 세기를 매겨 핵심(둘 다 MUST)만 따로 재현을 셉니다
    graded = await judge("edge", [_as_edge(it) for it in positives], gate, sol, instructions)
    have = {f"{mid}|{s}|{t}|{d}" for mid, es in edges.items() for s, t, d in es}
    rows = [
        "",
        "## 관계" + (" (4묶음)" if instructions == "judge_group" else ""),
        "",
        "| 회의 | 요약 | 간선 | 판정 | 둘 다 맞음 | 둘 다 틀림 | 한쪽 틀림 | 잡음·갈림 | 후보 양성 | 놓침 |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    tot: dict[str, int] = {}
    by_type: dict[str, dict[str, int]] = {}
    for mid, (_, items) in cases.items():
        grades = [
            (it["id"].split("|")[2], _verdict(judged_edges.get(it["id"], {})))
            for it in edge_items
            if it["id"].startswith(f"{mid}|")
        ]
        e = {v: sum(1 for _, x in grades if x == v) for v in _VERDICTS}
        pos = [it for it in positives if it["id"].startswith(f"{mid}|")]
        missed = sum(1 for it in pos if it["id"] not in have)
        for k, v in (*e.items(), ("total", len(edges[mid])), ("judged", len(grades))):
            tot[k] = tot.get(k, 0) + v
        for kind, v in grades:
            by_type.setdefault(kind, dict.fromkeys(_VERDICTS, 0))[v] += 1
        rows.append(
            f"| {mid} | {len(items)} | {len(edges[mid])} | {len(grades)} | {e['right']} | {e['both_wrong']} | "
            f"{e['one_wrong']} | {e['other']} | {len(pos)} | {missed} |"
        )
    core = [it["id"] for it in positives if _both(graded.get(it["id"], {}), ("MUST",))]
    misses: dict[str | None, int] = {}
    for it in positives:
        if it["id"] in have:
            continue
        mid, a, _, b = it["id"].split("|")
        why = was_candidate(got[mid], a, b)
        misses[why] = misses.get(why, 0) + 1
    found = sum(1 for it in positives if it["id"] in have)
    core_found = sum(1 for c in core if c in have)
    n_items = sum(len(items) for _, items in cases.values())
    judged = tot.get("judged", 0)
    rows += [
        "",
        f"- 간선 {tot.get('total', 0)}개 · 요약당 {tot.get('total', 0) / max(1, n_items):.2f}",
        f"- 정밀(판정자 둘 다 맞음) {_ratio(tot.get('right', 0), judged)} · "
        f"둘 다 틀림 {_ratio(tot.get('both_wrong', 0), judged)} · 한쪽 틀림 {_ratio(tot.get('one_wrong', 0), judged)}",
        f"- 전체 표본 재현(판정자 둘 다 있다고 본 후보 쌍 중 낸 것) {_ratio(found, len(positives))}",
        f"- 도달 후보 판단 재현(후보로 보여 준 양성 쌍 중 낸 것) {_ratio(found, found + misses.get('reached', 0))}",
        f"- 핵심 재현(그중 판정자 둘 다 MUST) {_ratio(core_found, len(core))}",
        f"- 놓침 원인: 탐색 놓침 {misses.get('search', 0)} · 판단 놓침 {misses.get('reached', 0)} · "
        f"확정 실패 {misses.get('failed', 0)} · 후보 기록 없음 {misses.get(None, 0)}",
        "",
        "| 종류 | 판정 | 둘 다 맞음 | 둘 다 틀림 | 한쪽 틀림 | 잡음·갈림 |",
        "|---|---|---|---|---|---|",
        *(
            f"| {k} | {sum(v.values())} | {v['right']} | {v['both_wrong']} | {v['one_wrong']} | {v['other']} |"
            for k, v in sorted(by_type.items())
        ),
        "",
        *_cost_lines(got),
    ]
    return "\n".join(rows) + "\n"


_VERDICTS = ("right", "both_wrong", "one_wrong", "other")


def _verdict(j: dict[str, Any]) -> str:
    """판정자 둘의 등급을 하나로 접습니다. 둘 다 MUST·USEFUL 이면 맞음, 둘 다 WRONG 이면 틀림입니다."""
    grades = [v.get("grade") for v in j.values()]
    if len(grades) == 2 and all(g in ("MUST", "USEFUL") for g in grades):
        return "right"
    if len(grades) == 2 and all(g == "WRONG" for g in grades):
        return "both_wrong"
    if "UNVERIFIED" in grades and "WRONG" not in grades:
        return "unverified"  # 관계가 아니라 앞 단계(명제의 인용)가 틀린 간선입니다
    return "one_wrong" if "WRONG" in grades else "other"


def view(got: dict[str, Any]) -> tuple[Callable[[str], str], str]:
    """(관계 이름을 채점 단위로 바꾸는 함수, 판정 지시문). 4묶음 회차면 묶음 단위로 판정합니다."""
    if any(
        g.get("prompt") in ("settle_reason2", "settle_relate6", "settle_reason_wide")
        for g in got.values()
    ):
        return group_of, "judge_reason2"
    if any(g.get("prompt") == "settle_reason" for g in got.values()):
        return group_of, "judge_reason"
    if any(g.get("grouped") for g in got.values()):
        return group_of, "judge_group"
    return (lambda t: t), "judge"


def labeled_edges(g: dict[str, Any], lab: Callable[[str], str]) -> set[tuple[str, str, str]]:
    return {(s, lab(t), d) for s, t, d in _all_edges(g)}


def labeled_pairs(items: Any, mid: str, lab: Callable[[str], str]) -> list[tuple[str, str, str]]:
    return list(dict.fromkeys((a, lab(k), b) for a, k, b in score.candidate_pairs(items, mid)))


def _both(j: dict[str, Any], grades: tuple[str, ...]) -> bool:
    return len(j) == 2 and all(v.get("grade") in grades for v in j.values())


def _as_edge(item: dict[str, str]) -> dict[str, str]:
    """후보 쌍 문장을 간선 판정 문장으로 바꿉니다. 같은 끝점·종류라 간선 판정 캐시와도 맞습니다."""
    text = item["text"].replace(" 가 출발 → 도착으로 성립하는가", ": 출발 → 도착", 1)
    return {"id": item["id"], "text": text}


def _ratio(n: int, d: int) -> str:
    return f"{n / d:.0%} ({n}/{d})" if d else "판정 가능한 쌍 없음"


def was_candidate(g: dict[str, Any], a: str, b: str) -> str | None:
    """놓친 쌍의 원인입니다. `reached`(성공한 확정에서 후보였음) · `failed`(실패한 확정에서만 후보였음) ·
    `search`(어느 확정에서도 후보가 아니었음) · None(후보 기록이 없는 회차)."""
    seen, in_failed = False, False
    for _, _, st in g.get("periodic", []):
        cands = getattr(st, "candidates", None)
        if cands is None:
            continue
        seen = True
        if b in {c for c, _ in cands.get(a, [])} or a in {c for c, _ in cands.get(b, [])}:
            if not st.failed and not getattr(st, "relate_failed", False):
                return "reached"
            in_failed = True
    if in_failed:
        return "failed"
    return "search" if seen else None


def _all_edges(g: dict[str, Any]) -> set[tuple[str, str, str]]:
    return {e for _, _, st in g.get("periodic", []) for e in getattr(st, "edges", ())}


def _cost_lines(got: dict[str, Any]) -> list[str]:
    seconds = sorted(
        t["seconds"] for t in TRACES if t.get("step") == "periodic-F1" and "seconds" in t
    )
    relate = sorted(t["seconds"] for t in TRACES if t.get("step") == "relate" and "seconds" in t)
    calls = [st for g in got.values() for _, _, st in g.get("periodic", [])]
    if not seconds or not calls:
        return []
    p95 = seconds[min(len(seconds) - 1, round(0.95 * (len(seconds) - 1)))]
    return [
        f"- 주기 호출 {len(calls)}번 · 지연 중앙 {statistics.median(seconds):.1f}s · p95 {p95:.1f}s",
        f"- 입력 평균 {statistics.mean(c.tokens_in for c in calls):.0f} · "
        f"출력 평균 {statistics.mean(c.tokens_out for c in calls):.0f} 토큰",
        *(
            [
                f"- 관계 노드 {len(relate)}번 · 지연 중앙 {statistics.median(relate):.1f}s · 최대 {relate[-1]:.1f}s"
            ]
            if relate
            else []
        ),
    ]
