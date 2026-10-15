"""관계 조건 여럿을 같은 자로 맞댑니다. 모든 조건의 간선을 묶음 단위로 바꿔 묶음 판정 하나로 재고, 재현은 합동 풀로 셉니다.

    uv run python -m benchmarks.live_agenda.v2.compare [--modules=decision_basis] <이름>=<회차 폴더> ...

합동 풀은 어느 조건이든 낸 간선 가운데 판정자 둘이 맞다고 본 것과, 예측과 독립인 후보 쌍 중 판정자 둘이 성립한다고 본 것의
합집합입니다(같은 회의들만). 간선은 표본 없이 전부 판정합니다(캐시). 결과는 첫 회차 폴더의 `compare.md` 에 씁니다.
"""

import asyncio
import pickle
import sys
from pathlib import Path
from typing import Any

from benchmarks.live_agenda.run import build_cases
from benchmarks.live_agenda.v2.judge import judge
from benchmarks.live_agenda.v2.link_eval import _all_edges, _both, _verdict, labeled_pairs
from benchmarks.live_agenda.v2.models import Codex
from benchmarks.live_agenda.v2.prompts import GROUPS, RELATIONS, group_of, use_modules
from benchmarks.live_agenda.v2.reason_gold import reason_gold
from benchmarks.live_agenda.v2.run import _edge_text, _pair_text, edge_text_cited

_INSTRUCTIONS = ["judge_group"]
_EDGES_ONLY = [False]
"""비교에 쓰는 판정 지시문입니다. `--judge=judge_reason` 으로 바꿉니다."""


async def _compare(arms: dict[str, list[Path]]) -> str:
    load = lambda r: pickle.loads((r / "preds.pkl").read_bytes())  # noqa: E731, S301 - 우리가 쓴 회차 파일
    got = {name: load(runs[0]) for name, runs in arms.items()}
    extra = {name: [load(r) for r in runs[1:]] for name, runs in arms.items()}
    meetings = sorted(set.intersection(*(set(g) for g in got.values())))
    cases = {
        m: (lines, [i for i in items if i.kind != "AGENDA"])
        for m, (lines, _, items) in build_cases(meetings).items()
    }
    kinds = {i.id: i.kind for _, items in cases.values() for i in items}
    edges = {
        name: {
            m: _in_scope(labeled_edges_raw(g[m]), kinds).intersection(
                *(_in_scope(labeled_edges_raw(o[m]), kinds) for o in extra[name])
            )
            for m in meetings
        }
        for name, g in got.items()
    }  # 회차를 + 로 이어 준 조건은 그 회차들이 모두 낸 간선(합의)만 셉니다
    union: dict[str, dict[str, str]] = {}
    pairs: dict[str, dict[str, str]] = {}
    for m in meetings:
        lines, items = cases[m]
        by_id = {i.id: i for i in items}
        for es in edges.values():
            for s, t, d in es[m]:
                union[f"{m}|{s}|{t}|{d}"] = {
                    "id": f"{m}|{s}|{t}|{d}",
                    "text": _text_for()(by_id[s], t, by_id[d], lines),
                }
        for a, k, b in labeled_pairs(items, m, group_of):
            pairs[f"{m}|{a}|{k}|{b}"] = {
                "id": f"{m}|{a}|{k}|{b}",
                "text": _pair_text(by_id[a], k, by_id[b], lines),
            }
    gate, sol = asyncio.Semaphore(3), Codex("sol")
    judged = await judge(_task(), list(union.values()), gate, sol, _INSTRUCTIONS[0])
    judged_pairs = (
        {}
        if _EDGES_ONLY[0]
        else await judge("pair", list(pairs.values()), gate, sol, _INSTRUCTIONS[0])
    )  # --edges-only 면 재현용 후보 쌍 판정을 건너뜁니다(정밀만 먼저 볼 때)
    golds = await asyncio.gather(
        *(reason_gold(cases[m][1], cases[m][0], gate, sol) for m in meetings)
    )  # 결정의 이유 정답(판정자 둘이 회의 전체로 고름). 재현 바닥(50%)을 재는 분모입니다
    strict = {(m, s, d) for m, (st, _) in zip(meetings, golds, strict=True) for s, d in st}
    loose = {(m, s, d) for m, (_, lo) in zip(meetings, golds, strict=True) for s, d in lo}
    pool = {k for k in union if _verdict(judged.get(k, {})) == "right"}
    pool |= {k for k in pairs if _both(judged_pairs.get(k, {}), ("YES",))}
    rows = [
        f"# 관계 조건 비교 (회의 {len(meetings)}개: {', '.join(meetings)})",
        "",
        "모든 조건의 간선을 4묶음 판정 하나로 쟀습니다. 재현의 분모는 합동 풀입니다.",
        "",
        f"합동 풀 {len(pool)}개",
        "",
        "| 조건 | 간선 | 요약당 | Sonnet 맞음 | 둘 다 맞음 | 둘 다 틀림 | 한쪽 틀림 | 잡음·갈림 | 근거 불일치 | 인용 맞는 간선 중 맞음 | 합동 풀 재현 | **정답 재현** | 넓은 정답 재현 |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    n_items = sum(len(items) for _, items in cases.values())
    for name in arms:
        keys = [f"{m}|{s}|{t}|{d}" for m in meetings for s, t, d in edges[name][m]]
        verdicts = [_verdict(judged.get(k, {})) for k in keys]
        son = sum(
            1
            for k in keys
            if (judged.get(k, {}).get("sonnet") or {}).get("grade") in ("MUST", "USEFUL")
        )
        n = len(keys)
        count = {
            v: verdicts.count(v)
            for v in ("right", "both_wrong", "one_wrong", "other", "unverified")
        }
        hit = len(pool & set(keys))
        rows.append(
            f"| {name} | {n} | {n / max(1, n_items):.2f} | {_pct(son, n)} | {_pct(count['right'], n)} | {_pct(count['both_wrong'], n)} | "
            f"{_pct(count['one_wrong'], n)} | {_pct(count['other'], n)} | {_pct(count['unverified'], n)} | "
            f"{_pct(count['right'], n - count['unverified'])} | {_pct(hit, len(pool))} | "
            f"{_pct(len(strict & _ids(edges[name])), len(strict))} | {_pct(len(loose & _ids(edges[name])), len(loose))} |"
        )
    names = list(GROUPS)
    rows += [
        "",
        "## 묶음별 (둘 다 맞음 / 간선)",
        "",
        "| 조건 | " + " | ".join(names) + " |",
        "|---" * (len(names) + 1) + "|",
    ]
    for name in arms:
        cells = []
        for group in names:
            keys = [
                f"{m}|{s}|{t}|{d}" for m in meetings for s, t, d in edges[name][m] if t == group
            ]
            right = sum(1 for k in keys if _verdict(judged.get(k, {})) == "right")
            cells.append(f"{right}/{len(keys)}")
        rows.append(f"| {name} | " + " | ".join(cells) + " |")
    return "\n".join(rows) + "\n"


def labeled_edges_raw(g: dict[str, Any]) -> set[tuple[str, str, str]]:
    return set(_all_edges(g))


def _in_scope(edges: set[tuple[str, str, str]], kinds: dict[str, str]) -> set[tuple[str, str, str]]:
    """켜 둔 관계 모듈 범위 안의 간선만 묶음 이름으로 남깁니다. 범위 밖 간선은 이 비교에서 세지 않습니다."""
    out = set()
    for s, t, d in edges:
        rule = RELATIONS.get(t)
        if rule and kinds[s] in rule["sources"] and kinds[d] in rule["targets"]:
            out.add((s, group_of(t), d))
    return out


def _ids(by_meeting: dict[str, set[tuple[str, str, str]]]) -> set[tuple[str, str, str]]:
    return {(m, s, d) for m, es in by_meeting.items() for s, _, d in es}


def _task() -> str:
    return "edge2" if _INSTRUCTIONS[0] in ("judge_reason2", "judge_core") else "edge"


def _text_for():  # noqa: ANN202
    """판정 지시문에 맞는 간선 문장입니다. judge_reason2 는 생성 입력과 같은 인용 발화를 보여 줍니다."""
    return edge_text_cited if _INSTRUCTIONS[0] in ("judge_reason2", "judge_core") else _edge_text


def _pct(n: int, d: int) -> str:
    return f"{n / d:.0%} ({n}/{d})" if d else "-"


if __name__ == "__main__":
    args = sys.argv[1:]
    while args and args[0].startswith("--"):
        flag = args.pop(0)
        if flag.startswith("--modules="):
            use_modules(flag.removeprefix("--modules=").split(","))
        elif flag == "--edges-only":
            _EDGES_ONLY[0] = True
        elif flag.startswith("--judge="):
            _INSTRUCTIONS[0] = flag.removeprefix("--judge=")
    arms = dict(a.split("=", 1) for a in args)
    paths = {k: [Path(x).expanduser() for x in v.split("+")] for k, v in arms.items()}
    text = asyncio.run(_compare(paths))
    target = next(iter(paths.values()))[0] / "compare.md"
    target.write_text(text, "utf-8")
    print(text)
