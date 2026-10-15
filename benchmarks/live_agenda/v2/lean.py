"""도입 판단에 필요한 것만 재는 짧은 회차입니다. 연결 노드(L1)와 회의 뒤 확정(F0) 둘만 돌립니다.

    uv run python -m benchmarks.live_agenda.v2.lean --tag l1 --meetings a,b,c,d [--role s] [--promote-min 3]

판단 준거(10-10 사용자 「판단 준거 넣고 가능할 때까지, 작게 작게」)는 `CRITERIA` 입니다. 결과는
`runs/<시각>-<태그>/` 의 lean.md(표·판정)·preds.pkl·timelines/(직접 읽는 덤프)입니다. 정답은 캐시에서 다시 씁니다.
"""

import argparse
import asyncio
import itertools
import json
import pickle
import statistics
import time
from collections import Counter
from dataclasses import replace
from typing import Any

from benchmarks.live_agenda.assign import Promotion
from benchmarks.live_agenda.run import HOME, build_cases
from benchmarks.live_agenda.timed import note
from benchmarks.live_agenda.v2 import score
from benchmarks.live_agenda.v2.candidates import coherent, relation_candidates
from benchmarks.live_agenda.v2.gold import full_refs
from benchmarks.live_agenda.v2.link import State, run_link
from benchmarks.live_agenda.v2.link_eval import relation_lines
from benchmarks.live_agenda.v2.models import TRACES, Codex, step
from benchmarks.live_agenda.v2.prompts import use_modules
from benchmarks.live_agenda.v2.readable import write_readable
from benchmarks.live_agenda.v2.relate import relate
from benchmarks.live_agenda.v2.settle import Settled, settle
from benchmarks.live_agenda.v2.timeline import render
from benchmarks.live_agenda.v2.windows import batch_of, batches

CRITERIA = {
    "실시간(주기 확정) 소속 ≥ 70%": lambda t: t.get("P", {"acc": 0.0})["acc"] >= 0.70,
    "회의 뒤 F0 소속 ≥ 80%": lambda t: t["F0"]["acc"] >= 0.80,
    "1개짜리 안건 ≤ 10% (F0)": lambda t: t["F0"]["single"] <= 0.10,
    "안건 수 비 0.5~2 (F0·주기 마지막, 회의 중앙)": lambda t: all(
        0.5 <= t[c]["ratio_median"] <= 2.0 for c in ("F0", "P") if c in t
    ),
}
"""옛 설계 실측(luna 실시간 39~41%, 회의 뒤 83~86%, 기준끼리 84%)에서 잡은 선입니다. 하나라도 못 넘으면 고칩니다.
실시간 안건은 10-10 06:3x 부터 연결 노드(L1)가 아니라 주기 확정으로 잽니다 — L1 은 같은 회의에서 44~93%로 흔들렸습니다."""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tag", required=True)
    parser.add_argument("--meetings", required=True)
    parser.add_argument("--role", default="s")
    parser.add_argument("--promote-min", type=int, default=Promotion().promote_min)
    parser.add_argument("--min-rounds", type=int, default=Promotion().min_rounds)
    parser.add_argument("--link", action="store_true", help="연결 노드(L1)도 돌려 비교")
    parser.add_argument(
        "--anchor", action="store_true", help="직전 주기 확정 결과를 다음 확정의 출발점으로"
    )
    parser.add_argument(
        "--every",
        type=int,
        default=0,
        help="주기 확정: 이 묶음 수마다 요약만으로 확정(0 이면 안 함)",
    )
    parser.add_argument(
        "--style",
        default="F1",
        choices=["F1", "F1c", "F1L", "F1M"],
        help="F1c = 근거 발화 없이 본문만",
    )
    parser.add_argument(
        "--incremental", type=int, default=0, help="증분 확정: 안건마다 대표 요약 수"
    )
    parser.add_argument(
        "--rrf-reps", action="store_true", help="대표 요약을 최근성·표면 겹침 RRF 로"
    )
    parser.add_argument(
        "--refresh",
        type=int,
        default=0,
        help="증분일 때 N번째 확정마다 전부 넣어 다시 정리(0 이면 안 함)",
    )
    parser.add_argument(
        "--relations",
        action="store_true",
        help="주기 확정이 새 요약의 관계 간선도 함께 냄(연결 호출)",
    )
    parser.add_argument(
        "--relate-node",
        action="store_true",
        help="안건 확정 뒤 관계 노드(관계 종류별 질문)를 따로 부름",
    )
    parser.add_argument(
        "--grouped",
        action="store_true",
        help="관계 노드를 4묶음(근거·반대·대응·구체화)으로 묻고 판정",
    )
    parser.add_argument(
        "--coherent",
        type=float,
        default=0.0,
        help="본문과 인용 발화의 겹침이 이 값 미만인 요약은 관계 후보에서 뺌(0 이면 안 뺌)",
    )
    parser.add_argument(
        "--prompt",
        default="",
        help="연결 지시문 이름(예: settle_relate). 주면 analysis 칸을 먼저 받음",
    )
    parser.add_argument(
        "--modules",
        default="",
        help="켤 관계 모듈(prompts/v2/relations/<이름>.md, 쉼표). 주면 묶음 판정",
    )
    parser.add_argument(
        "--fresh-until",
        type=int,
        default=0,
        help="요약이 이 수 미만인 동안은 출발점 없이 전부 넣어 확정",
    )
    args = parser.parse_args()
    global _RRF_REPS, _FRESH_UNTIL, _RELATIONS, _RELATE_NODE, _GROUPED
    _FRESH_UNTIL = args.fresh_until
    _RELATIONS = args.relations
    _RELATE_NODE = args.relate_node
    _GROUPED = args.grouped or bool(args.modules)
    _VARIANT[0] = args.prompt
    _COHERENT[0] = args.coherent
    if args.modules:
        _MODULES_USED[:] = args.modules.split(",")
        use_modules(_MODULES_USED)
    _RRF_REPS = args.rrf_reps
    policy = Promotion(promote_min=args.promote_min, min_rounds=args.min_rounds)
    asyncio.run(
        _run(
            args.tag,
            args.meetings.split(","),
            args.role,
            policy,
            args.every,
            args.link,
            args.anchor,
            args.style,
            args.incremental,
            args.refresh,
        )
    )


async def _run(
    tag: str,
    ids: list[str],
    role: str,
    policy: Promotion,
    every: int,
    link: bool,
    anchor: bool,
    style: str = "F1",
    incremental: int = 0,
    refresh: int = 0,
) -> None:
    out = HOME / "runs" / f"{time.strftime('%Y%m%d-%H%M%S')}-{tag}"
    (out / "timelines").mkdir(parents=True)
    cases = {
        m: (lines, [i for i in items if i.kind != "AGENDA"])
        for m, (lines, _, items) in build_cases(ids).items()
    }
    sonnet_gate, sol, model = asyncio.Semaphore(3), Codex("sol"), Codex(role)

    async def one(mid: str) -> dict[str, Any]:
        lines, items = cases[mid]
        step.set({"meeting": mid, "role": "gold", "step": "gold"})
        refs = await full_refs(lines, items, sonnet_gate, sol)
        step.set({"meeting": mid, "role": role, "step": "link-L1"})
        l1 = await run_link("L1", model, items, lines, policy) if link else None
        step.set({"meeting": mid, "role": role, "step": "settle-F0"})
        f0 = await settle("F0", model, items, lines, None)
        periodic: list[tuple[int, list[Any], Settled]] = []
        linked: set[str] = set()
        if every:
            step.set({"meeting": mid, "role": role, "step": "periodic-F1"})
            index = batch_of(batches(lines))
            for end in range(every, index[-1] + every + 1, every):
                upto = next((k for k, b in enumerate(index) if b >= end), len(lines))
                sub = [i for i in items if max(i.lines) < upto]
                if not sub:
                    continue
                prev = periodic[-1][2] if periodic else None
                new = (
                    [i.id for i in sub if i.id not in linked] if _RELATIONS or _RELATE_NODE else []
                )
                cands = (
                    relation_candidates(
                        [i for i in sub if i.id in set(new) and _ok(i, lines)],
                        sorted(
                            (i for i in sub if i.id in linked and _ok(i, lines)),
                            key=lambda i: max(i.lines),
                        ),
                        dict(prev.members) if prev is not None and not prev.failed else {},
                    )
                    if _RELATIONS
                    else None
                )
                full_turn = refresh and len(periodic) % refresh == refresh - 1
                if (
                    len(sub) < _FRESH_UNTIL
                ):  # 요약이 적은 초반은 직전 결과에 묶이지 않게 매번 전부 넣어 새로 확정합니다
                    got_f = await settle(
                        style,
                        model,
                        sub,
                        lines[:upto],
                        None,
                        new,
                        cands,
                        grouped=_GROUPED,
                        variant=_VARIANT[0],
                    )
                    got_f = await _related(model, mid, got_f, sub, linked, new, lines[:upto])
                    periodic.append((upto, sub, got_f))
                    if not got_f.failed and not got_f.relate_failed:
                        linked.update(new)
                    continue
                if incremental and prev is not None and not prev.failed and not full_turn:
                    got_p = await _incremental(
                        model, style, sub, lines[:upto], prev, incremental, new, cands
                    )
                else:
                    live = _as_state(prev) if anchor and prev is not None else None
                    got_p = await settle(
                        style,
                        model,
                        sub,
                        lines[:upto],
                        live,
                        new,
                        cands,
                        grouped=_GROUPED,
                        variant=_VARIANT[0],
                    )
                got_p = await _related(model, mid, got_p, sub, linked, new, lines[:upto])
                periodic.append((upto, sub, got_p))
                if not got_p.failed and not got_p.relate_failed:
                    linked.update(new)
        if l1 is not None:
            (out / "timelines" / f"{mid}.md").write_text(render(items, l1, f0), "utf-8")
        note(f"lean {tag} {mid} 끝")
        return {
            "refs": refs,
            "L1": l1,
            "F0": f0,
            "periodic": periodic,
            "grouped": _GROUPED,
            "modules": tuple(_MODULES_USED),
            "prompt": _VARIANT[0],
            "coherent": _COHERENT[0],
        }

    got = dict(zip(ids, await asyncio.gather(*(one(m) for m in ids)), strict=True))
    (out / "preds.pkl").write_bytes(pickle.dumps(got))
    (out / "traces.jsonl").write_text(
        "".join(json.dumps(t, ensure_ascii=False) + "\n" for t in TRACES), "utf-8"
    )
    report = _report(tag, policy, cases, got)
    if _RELATIONS or _RELATE_NODE:
        report += await relation_lines(cases, got, sonnet_gate, sol)
    (out / "lean.md").write_text(report, "utf-8")
    await write_readable(out, cases, got, sonnet_gate, sol)
    print(out)


def _ok(item: Any, lines: list[Any]) -> bool:
    return not _COHERENT[0] or coherent(item, lines, _COHERENT[0])


async def _related(
    model: Codex,
    mid: str,
    st: Settled,
    sub: list[Any],
    linked: set[str],
    new: list[str],
    lines: list[Any],
) -> Settled:
    """관계 노드를 켠 회차면 확정된 안건으로 관계 후보를 고르고 관계 노드를 부릅니다."""
    if not _RELATE_NODE or st.failed or not new:
        return st
    fresh = set(new)
    older = sorted((i for i in sub if i.id in linked), key=lambda i: max(i.lines))
    token = step.set({"meeting": mid, "role": "relate", "step": "relate"})
    try:
        edges, asked, failed = await relate(
            model,
            [i for i in sub if i.id in fresh],
            older,
            dict(st.members),
            st.agendas,
            lines,
            grouped=_GROUPED,
        )
    finally:
        step.reset(token)
    return replace(st, edges=edges, candidates=asked, relate_failed=failed)


def _bcubed_lines(cases: dict[str, Any], got: dict[str, Any]) -> list[str]:
    """판정자 표 넷과 B-cubed F1 로 맞댑니다. 판정자끼리의 값이 그 회의에서 닿을 수 있는 천장입니다."""
    out = [
        "",
        "| 회의 | 요약 | 판정자끼리 | F0 | 주기 확정 | 주기 소속 재현 | 주기 안건 재현 |",
        "|---|---|---|---|---|---|---|",
    ]
    acc: list[tuple[int, float, float, float]] = []
    recalls: list[tuple[float, int, int]] = []
    for mid, g in got.items():
        ids = [i.id for i in cases[mid][1]]
        votes = [{p: r.members.get(p) for p in ids} for r in g["refs"] if r is not None]
        ceil = statistics.mean(score.bcubed(a, b) for a, b in itertools.permutations(votes, 2))
        f0 = statistics.mean(
            score.bcubed({p: g["F0"].members.get(p) for p in ids}, v) for v in votes
        )
        parts, prev = [], None
        for _, sub, st in g.get("periodic", []):
            st = prev if st.failed and prev is not None else st
            prev = st
            sid = [i.id for i in sub]
            pm = {p: st.members.get(p) for p in sid}
            parts.append(
                (len(sid), statistics.mean(score.bcubed(pm, {p: v[p] for p in sid}) for v in votes))
            )
        per = sum(n * f for n, f in parts) / sum(n for n, _ in parts) if parts else float("nan")
        acc.append((len(ids), ceil, f0, per))
        last = {p: prev.members.get(p) for p in ids} if prev is not None else dict.fromkeys(ids)
        rec = statistics.mean(score.bcubed_pr(last, v)[1] for v in votes)
        found = [score.agenda_recall(last, v) for v in votes]
        hit, total = sum(f for f, _ in found), sum(t for _, t in found)
        recalls.append((rec, hit, total))
        out.append(
            f"| {mid} | {len(ids)} | {ceil:.2f} | {f0:.2f} | {per:.2f} | {rec:.2f} | {hit}/{total} |"
        )
    mean = [statistics.mean(a[k] for a in acc) for k in (1, 2, 3)]
    r_mean = statistics.mean(r for r, _, _ in recalls)
    r_hit, r_total = sum(h for _, h, _ in recalls), sum(t for _, _, t in recalls)
    out.append(
        f"| 회의 평균 | | {mean[0]:.2f} | {mean[1]:.2f} ({mean[1] / mean[0]:.0%}) | {mean[2]:.2f} ({mean[2] / mean[0]:.0%}) "
        f"| {r_mean:.2f} | {r_hit / max(1, r_total):.0%} |"
    )
    out.append("")
    out.append(
        "주기 재현은 회의 끝 시점의 주기 확정 결과를 판정자 표 넷과 맞댄 평균입니다. 소속 재현은 B-cubed 재현, "
        f"안건 재현은 판정자 안건 중 소속 겹침 {score.AGENDA_MATCH} 이상인 예측 안건이 있는 비율입니다."
    )
    return out


_FRESH_UNTIL = 0
_RRF_REPS = False
_RELATIONS = False
_RELATE_NODE = False
_MODULES_USED: list[str] = []
_VARIANT = [""]
_COHERENT = [0.0]
_GROUPED = False


def _grams(text: str) -> set[str]:
    t = "".join(text.split())
    return {t[i : i + 2] for i in range(len(t) - 1)}


async def _incremental(
    model: Codex,
    style: str,
    sub: list[Any],
    lines: list[Any],
    prev: Settled,
    reps: int,
    new: list[str] | None = None,
    cands: dict[str, list[tuple[str, str]]] | None = None,
) -> Settled:
    """직전 확정의 안건마다 최근 소속 요약 `reps` 개만 대표로 남기고, 새 요약·안건 밖 요약과 함께 다시 확정합니다.

    옛 연결 노드의 꼬리(안건 + 최근 소속 요약)와 같은 생각입니다. 대표 요약의 새 소속으로 새 안건 번호를 직전 번호에
    대응하고, 보내지 않은 요약은 직전 소속을 그대로 이어받습니다. 입력이 회의 길이와 무관하게 거의 일정합니다."""
    line_of = {i.id: max(i.lines) for i in sub}
    rep_ids: set[str] = set()
    fresh_items = [i for i in sub if i.id not in prev.members]
    query = set().union(*(_grams(i.content) for i in fresh_items)) if fresh_items else set()
    for aid in prev.agendas:
        mem = sorted(
            (p for p, a in prev.members.items() if a == aid and p in line_of),
            key=line_of.__getitem__,
        )
        if _RRF_REPS:  # 최근성과 새 요약과의 표면 겹침을 RRF 로 섞어 대표를 고릅니다(옛 연결 노드의 선별과 같은 축)
            by_id = {i.id: i for i in sub}
            recent = {p: r for r, p in enumerate(reversed(mem))}
            surface = {
                p: r
                for r, p in enumerate(
                    sorted(mem, key=lambda p: -len(query & _grams(by_id[p].content)))
                )
            }
            mem = sorted(mem, key=lambda p: 1 / (60 + recent[p]) + 1 / (60 + surface[p]))
        rep_ids.update(mem[-reps:])
    wanted = {
        c for cs in (cands or {}).values() for c, _ in cs
    }  # 관계 후보도 입력에 실어야 모델이 봅니다
    send = [i for i in sub if i.id in rep_ids or i.id in wanted or prev.members.get(i.id) is None]
    live = _as_state(
        Settled({p: prev.members.get(p) for p in rep_ids}, prev.agendas, prev.status, False, 0)
    )
    got = await settle(
        style, model, send, lines, live, new or (), cands, grouped=_GROUPED, variant=_VARIANT[0]
    )
    if got.failed:
        return got
    mapping = score.align(
        {p: prev.members.get(p) for p in rep_ids}, {p: got.members.get(p) for p in rep_ids}
    )
    fresh = iter(range(max(prev.agendas, default=0) + 1, 10**6))
    new_id = {a: mapping.get(a) or next(fresh) for a in got.agendas}
    follow = _follow(prev, {p: got.members[p] for p in rep_ids if p in got.members}, new_id)
    members = {i.id: follow.get(prev.members.get(i.id), prev.members.get(i.id)) for i in sub}
    members.update({p: (None if a is None else new_id[a]) for p, a in got.members.items()})
    alive = {a for a in members.values() if a is not None}
    agendas = {
        k: t
        for k, t in (dict(prev.agendas) | {new_id[a]: t for a, t in got.agendas.items()}).items()
        if k in alive
    }
    status = dict(prev.status) | {new_id[a]: x for a, x in got.status.items()}
    return Settled(
        members, agendas, status, False, got.tokens_in, got.tokens_out, got.edges, got.candidates
    )


def _follow(
    prev: Settled, got: dict[str, int | None], new_id: dict[int, int]
) -> dict[int, int | None]:
    """옛 안건마다 그 대표 요약이 가장 많이 옮겨 간 새 안건을 돌려줍니다. 보내지 않은 요약이 이를 따라가야 합치기·빼기가 남습니다."""
    out: dict[int, int | None] = {}
    for aid in prev.agendas:
        moved = Counter(
            None if a is None else new_id[a] for p, a in got.items() if prev.members.get(p) == aid
        )
        if moved:
            out[aid] = moved.most_common(1)[0][0]
    return out


def _as_state(st: Settled) -> State | None:
    """직전 확정을 회의 중 상태로 바꿔 다음 확정의 출발점으로 줍니다. 실패한 확정은 넘기지 않습니다."""
    if st.failed:
        return None
    members = {p: a for p, a in st.members.items() if a is not None}
    return State(
        agendas=dict(st.agendas),
        done={a for a, x in st.status.items() if x == "DONE"},
        members=members,
    )


def _report(tag: str, policy: Promotion, cases: dict[str, Any], got: dict[str, Any]) -> str:
    rows: list[str] = []
    per: dict[str, list[dict[str, Any]]] = {"L1": [], "F0": []}
    for mid, g in got.items():
        _, items = cases[mid]
        gold, agreed = score.agreed_members(g["refs"], items)
        n_gold = len(g["refs"][0].agendas) if g["refs"] and g["refs"][0] else 0
        for cond in ("L1", "F0"):
            if g[cond] is None:
                continue
            members = g[cond].final.members if cond == "L1" else g[cond].members
            full = {i.id: members.get(i.id) for i in items}
            m = score.membership_scores(full, gold, agreed, n_gold)
            sizes = [
                sum(1 for a in full.values() if a == k)
                for k in {a for a in full.values() if a is not None}
            ]
            m["agendas"], m["singles"] = len(sizes), sum(1 for s in sizes if s == 1)
            per[cond].append(m)
            rows.append(
                f"| {mid} | {cond} | {m['hit']}/{m['n']} | {m['attached']}/{m['gold_attached']} | "
                f"{m['agendas']}/{n_gold} | {m['singles']} | {m['split']} | {m['merge']} |"
            )
    p_hit = p_n = 0
    p_ratio: list[float] = []
    for mid, g in got.items():
        if not g.get("periodic"):
            continue
        _, items = cases[mid]
        gold, agreed = score.agreed_members(g["refs"], items)
        n_gold = len(g["refs"][0].agendas) if g["refs"] and g["refs"][0] else 0
        hit = n = tok = 0
        prev = None
        for upto, sub, st in g["periodic"]:
            st = prev if st.failed and prev is not None else st  # 실패하면 화면은 직전 결과를 유지
            prev = st
            full = {i.id: st.members.get(i.id) for i in sub}
            m = score.membership_scores(full, gold, {p for p in agreed if p in full}, n_gold)
            hit, n, tok = hit + m["hit"], n + m["n"], tok + st.tokens_in
            rows.append(
                f"| {mid} | 주기@{upto}줄 | {m['hit']}/{m['n']} | {m['attached']}/{m['gold_attached']} | {len(st.agendas)}/{n_gold} | - | {m['split']} | {m['merge']} |"
            )
        p_hit, p_n = p_hit + hit, p_n + n
        p_ratio.append(len(prev.agendas) / n_gold if prev and n_gold else 0.0)
        rows.append(
            f"| {mid} | 주기 합 | {hit}/{n} | 호출 {len(g['periodic'])} · 입력 {tok} | | | | |"
        )
    total: dict[str, dict[str, float]] = {}
    for cond, ms in per.items():
        if not ms:
            continue
        total[cond] = {
            "acc": sum(m["hit"] for m in ms) / max(1, sum(m["n"] for m in ms)),
            "attach_ratio": sum(m["attached"] for m in ms)
            / max(1, sum(m["gold_attached"] for m in ms)),
            "single": sum(m["singles"] for m in ms) / max(1, sum(m["agendas"] for m in ms)),
            "ratio_median": statistics.median(m["agenda_ratio"] or 0.0 for m in ms),
        }
    if p_n:
        total["P"] = {
            "acc": p_hit / p_n,
            "attach_ratio": 1.0,
            "single": 0.0,
            "ratio_median": statistics.median(p_ratio),
        }
    verdict = {k: ("통과" if f(total) else "미달") for k, f in CRITERIA.items()}
    lines = [
        f"# {tag} (승격 {policy.promote_min}개·{policy.min_rounds}바퀴)",
        "",
        "| 회의 | 조건 | 소속 일치 | 붙임/정답 | 안건/정답 | 1개짜리 | 분할 | 병합 |",
        "|---|---|---|---|---|---|---|---|",
        *rows,
        "",
        "| 조건 | 소속 | 붙임 비 | 1개짜리 비율 | 안건 수 비(중앙) |",
        "|---|---|---|---|---|",
        *(
            f"| {c} | {t['acc']:.0%} | {t['attach_ratio']:.0%} | {t['single']:.0%} | {t['ratio_median']:.2f} |"
            for c, t in total.items()
        ),
        "",
        "판단 준거: " + " · ".join(f"{k} {v}" for k, v in verdict.items()),
        *_bcubed_lines(cases, got),
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
