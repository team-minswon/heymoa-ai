"""관계 판정자를 검증합니다. 답이 분명히 틀린 간선을 만들어 판정자에게 보이고, 판정자가 WRONG 으로 잡는 비율을 셉니다.

    uv run python -m benchmarks.live_agenda.v2.judge_check <맞음 간선을 가져올 회차 폴더> [--modules=decision_basis]

주입 셋: 다른 회의의 인사이트 → 이 회의의 결정 · 맞음으로 판정된 간선의 방향 뒤집기 · 정답에서 안건이 다른 인사이트 → 결정.
결과는 `judge-check.md` 로 회차 폴더에 씁니다. 판정은 회차 판정과 같은 지시문(묶음 판정)과 같은 캐시를 씁니다.
"""

import asyncio
import pickle
import random
import sys
from pathlib import Path
from typing import Any

from benchmarks.live_agenda.run import build_cases
from benchmarks.live_agenda.v2 import score
from benchmarks.live_agenda.v2.judge import judge
from benchmarks.live_agenda.v2.link_eval import _all_edges, _verdict
from benchmarks.live_agenda.v2.models import Codex
from benchmarks.live_agenda.v2.prompts import GROUPS, use_modules
from benchmarks.live_agenda.v2.run import _edge_text, _ev, edge_text_cited, ev_cited

_PER_SET = 30
_JUDGE = ["judge_group"]
_TASK = ["edge"]
_SOURCES = {"INSIGHT", "STATUS_REPORT", "ISSUE"}


async def _check(run: Path) -> str:
    got = pickle.loads((run / "preds.pkl").read_bytes())  # noqa: S301 - 우리가 쓴 회차 파일
    cases = {
        m: (lines, [i for i in items if i.kind != "AGENDA"])
        for m, (lines, _, items) in build_cases(list(got)).items()
    }
    label = next(iter(GROUPS))
    rng = random.Random(15)  # noqa: S311 - 재현되는 주입
    meetings = sorted(cases)
    sets: dict[str, list[tuple[str, Any, Any, Any]]] = {
        "다른 회의": [],
        "방향 뒤집기": [],
        "다른 안건": [],
    }
    for _ in range(_PER_SET):
        a, b = rng.sample(meetings, 2)
        src = rng.choice([i for i in cases[a][1] if i.kind in _SOURCES])
        dst = rng.choice([i for i in cases[b][1] if i.kind == "DECISION"] or cases[b][1])
        sets["다른 회의"].append((a, src, dst, (cases[a][0], cases[b][0])))
    for m in meetings:
        lines, items = cases[m]
        by_id = {i.id: i for i in items}
        for s, _, d in sorted(_all_edges(got[m]))[:3]:
            sets["방향 뒤집기"].append((m, by_id[d], by_id[s], lines))
        gold, agreed = score.agreed_members(got[m]["refs"], items)
        srcs = [i for i in items if i.kind in _SOURCES and i.id in agreed and gold.get(i.id)]
        dsts = [i for i in items if i.kind == "DECISION" and i.id in agreed and gold.get(i.id)]
        pairs = [(s, d) for s in srcs for d in dsts if gold[s.id] != gold[d.id]]
        for s, d in rng.sample(pairs, min(3, len(pairs))):
            sets["다른 안건"].append((m, s, d, lines))
    rows = [
        "# 판정자 검증(주입)",
        "",
        "| 주입 | 수 | 둘 다 WRONG | 한쪽만 WRONG | 둘 다 맞음 |",
        "|---|---|---|---|---|",
    ]
    gate, sol = asyncio.Semaphore(3), Codex("sol")
    for name, rows_in in sets.items():
        items = [
            {"id": f"check|{name}|{k}", "text": _text(s, label, d, lines)}
            for k, (_, s, d, lines) in enumerate(rows_in[:_PER_SET])
        ]
        judged = await judge(_TASK[0], items, gate, sol, _JUDGE[0])
        verdicts = [_verdict(judged.get(it["id"], {})) for it in items]
        n = len(items)
        rows.append(
            f"| {name} | {n} | {verdicts.count('both_wrong')} | {verdicts.count('one_wrong')} | "
            f"{verdicts.count('unverified')} | {verdicts.count('right')} |"
        )
    return "\n".join(rows) + "\n"


def _text(src: Any, label: str, dst: Any, lines: Any) -> str:
    """다른 회의 주입은 출발·도착이 각자 자기 회의 전사에서 근거를 읽습니다."""
    if _JUDGE[0] == "judge_reason2":
        if isinstance(lines, tuple):
            return f"관계 {label}: 출발 → 도착\n  출발 {ev_cited(src, lines[0])}\n  도착 {ev_cited(dst, lines[1])}"
        return edge_text_cited(src, label, dst, lines)
    if isinstance(lines, tuple):
        return (
            f"관계 {label}: 출발 → 도착\n  출발 {_ev(src, lines[0])}\n  도착 {_ev(dst, lines[1])}"
        )
    return _edge_text(src, label, dst, lines)


if __name__ == "__main__":
    args = sys.argv[1:]
    modules = [a.removeprefix("--modules=") for a in args if a.startswith("--modules=")]
    if modules:
        use_modules(modules[0].split(","))
    judges = [a.removeprefix("--judge=") for a in args if a.startswith("--judge=")]
    if judges:
        _JUDGE[0] = judges[0]
        _TASK[0] = "edge2" if judges[0] == "judge_reason2" else "edge"
    run = Path(next(a for a in args if not a.startswith("--"))).expanduser()
    text = asyncio.run(_check(run))
    (run / "judge-check.md").write_text(text, "utf-8")
    print(text)
