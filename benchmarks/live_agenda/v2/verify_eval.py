"""2단계 검증기를 회차 출력에 걸고 같은 자로 잽니다. 검증기는 luna 이고, 판정자와 같은 기준 문장·같은 입력(judge_reason2)을 씁니다.

    uv run python -m benchmarks.live_agenda.v2.verify_eval <회차 폴더>[+<회차 폴더>…] [--passes=1]

회차를 + 로 이으면 그 출력의 합집합에 검증기를 겁니다. 검증 등급은 `verify-grades.json` 으로 첫 회차 폴더에 남겨, 통과 규칙을 바꿔
다시 셀 때 부르지 않습니다. 판정(Sonnet·sol)과 정답은 캐시를 씁니다.
"""

import asyncio
import collections
import json
import pickle
import sys
from pathlib import Path
from typing import Any

from benchmarks.live_agenda.run import build_cases
from benchmarks.live_agenda.v2.judge import _ask, judge
from benchmarks.live_agenda.v2.link_eval import _all_edges, _verdict
from benchmarks.live_agenda.v2.models import Codex
from benchmarks.live_agenda.v2.prompts import use_modules
from benchmarks.live_agenda.v2.reason_gold import reason_gold
from benchmarks.live_agenda.v2.run import edge_text_cited

_PASS = ("MUST", "USEFUL")
_CHUNK = 10


async def _evaluate(runs: list[Path], passes: int) -> str:
    got = [pickle.loads((r / "preds.pkl").read_bytes()) for r in runs]  # noqa: S301 - 우리가 쓴 회차 파일
    meetings = sorted(set.intersection(*(set(g) for g in got)))
    cases = build_cases(meetings)
    union = {
        (m, s, d) for g in got for m in meetings for s, t, d in _all_edges(g[m]) if t == "SUPPORTS"
    }
    items = []
    for m, s, d in sorted(union):
        lines, _, its = cases[m]
        by = {i.id: i for i in its}
        items.append(
            {"id": f"{m}|{s}|{d}", "text": edge_text_cited(by[s], "결정의 근거", by[d], lines)}
        )
    gate, luna, sol = asyncio.Semaphore(3), Codex("sm"), Codex("sol")
    judged = await judge("edge2", items, gate, sol, "judge_reason2")
    grades: dict[str, list[str]] = collections.defaultdict(list)
    for _ in range(passes):
        for out in await asyncio.gather(
            *(
                _ask("sol", "edge2", items[i : i + _CHUNK], gate, luna, "judge_reason2")
                for i in range(0, len(items), _CHUNK)
            )
        ):
            for k, v in out.items():
                grades[k].append(v.get("grade"))
    (runs[0] / "verify-grades.json").write_text(json.dumps(grades, ensure_ascii=False), "utf-8")
    gold: set[tuple[str, str, str]] = set()
    loose: set[tuple[str, str, str]] = set()
    for m in meetings:
        lines, _, its = cases[m]
        strict, wide = await reason_gold([i for i in its if i.kind != "AGENDA"], lines, gate, sol)
        gold |= {(m, s, d) for s, d in strict}
        loose |= {(m, s, d) for s, d in wide}
    rows = [
        "| 회의 | 단계 | 간선 | 둘 다 맞음 | 둘 다 틀림 | 근거 불일치 | 정답 재현 | 넓은 정답 재현 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    stages: dict[str, set[Any]] = {
        "1단계 출력": union,
        "검증 통과": {tuple(k.split("|")) for k, g in grades.items() if g and g[0] in _PASS},
    }
    groups = {
        "전체": lambda m: True,
        "AMI": lambda m: not m.startswith("0R"),
        "운영": lambda m: m.startswith("0R"),
    }
    for group, keep in groups.items():
        g_strict = {k for k in gold if keep(k[0])}
        g_loose = {k for k in loose if keep(k[0])}
        for name, edges in stages.items():
            mine = {k for k in edges if keep(k[0])}
            c = collections.Counter(_verdict(judged.get("|".join(k), {})) for k in mine)
            n = len(mine)
            rows.append(
                f"| {group} | {name} | {n} | {_pct(c['right'], n)} | {_pct(c['both_wrong'], n)} | "
                f"{_pct(c['unverified'], n)} | {_pct(len(mine & g_strict), len(g_strict))} | "
                f"{_pct(len(mine & g_loose), len(g_loose))} |"
            )
    return "\n".join(rows) + "\n"


def _pct(n: int, d: int) -> str:
    return f"{n / d:.0%} ({n}/{d})" if d else "-"


if __name__ == "__main__":
    args = sys.argv[1:]
    passes = int(next((a.split("=")[1] for a in args if a.startswith("--passes=")), "1"))
    use_modules(["decision_basis"])
    runs = [
        Path(x).expanduser() for x in next(a for a in args if not a.startswith("--")).split("+")
    ]
    text = asyncio.run(_evaluate(runs, passes))
    (runs[0] / "verify.md").write_text(text, "utf-8")
    print(text)
