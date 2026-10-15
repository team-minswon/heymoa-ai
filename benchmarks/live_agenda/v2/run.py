"""설계 v2 1단계 한 회차입니다. 정답 → 조건별 예측(student·teacher) → 판정 → 채점·보고 순서로 돕니다.

    uv run python -m benchmarks.live_agenda.v2.run --tag v2-r1 [--meetings ES2008c] [--roles s,t]

결과는 `~/heymoa-experiments/live-agenda/runs/<시각>-<태그>/` 의 records.json · report.md 입니다. 정답과 판정은 캐시라
같은 지시문·같은 입력이면 회차 사이에 고정됩니다.
"""

import argparse
import asyncio
import json
import pickle
import time
from collections.abc import Sequence
from typing import Any

from benchmarks.live_agenda.assign import Item, Promotion, assign
from benchmarks.live_agenda.run import HOME, MEETINGS, build_cases
from benchmarks.live_agenda.timed import Timed, note
from benchmarks.live_agenda.v2 import report, score
from benchmarks.live_agenda.v2.drift import run_drift, titles_at
from benchmarks.live_agenda.v2.gold import full_refs, prefix_refs
from benchmarks.live_agenda.v2.judge import judge
from benchmarks.live_agenda.v2.link import run_link
from benchmarks.live_agenda.v2.models import ROLES, TRACES, Codex, step
from benchmarks.live_agenda.v2.settle import settle
from benchmarks.live_agenda.v2.snippet import focus
from benchmarks.live_agenda.v2.windows import opening, sentence_cut
from benchmarks.meeting_links.codex import CodexRegistry

EDGE_SAMPLE = 15
REPLAY = (1 / 3, 2 / 3)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tag", required=True)
    parser.add_argument("--meetings", default=",".join(MEETINGS))
    parser.add_argument("--roles", default="s,t")
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument(
        "--gold-only", action="store_true", help="정답만 만들어 캐시에 두고 끝냅니다"
    )
    args = parser.parse_args()
    asyncio.run(
        _run(
            args.tag,
            args.meetings.split(","),
            args.roles.split(","),
            args.concurrency,
            args.gold_only,
        )
    )


async def _run(
    tag: str, ids: Sequence[str], roles: Sequence[str], concurrency: int, gold_only: bool = False
) -> None:
    out = HOME / "runs" / f"{time.strftime('%Y%m%d-%H%M%S')}-{tag}"
    out.mkdir(parents=True)
    cases = {
        mid: (lines, spans, [i for i in items if i.kind != "AGENDA"])
        for mid, (lines, spans, items) in build_cases(ids).items()
    }
    """옛 운영 분류기가 남긴 AGENDA 요약은 뺍니다. 내용이 안건이 아닌 일반 문장이고, 새 설계에서 안건은 연결 노드가 만듭니다."""
    sonnet_gate, codex_gate = asyncio.Semaphore(3), asyncio.Semaphore(concurrency)
    sol = Codex("sol")
    models = {r: Codex(r) for r in roles}
    policy = Promotion()

    async def gold_of(mid: str) -> dict[str, Any]:
        lines, _, items = cases[mid]
        step.set({"meeting": mid, "role": "gold", "step": "gold"})
        full = await full_refs(lines, items, sonnet_gate, sol)
        prefixes = {}
        for frac in REPLAY:
            upto = int(len(lines) * frac)
            prefixes[frac] = (upto, await prefix_refs(lines, items, upto, sonnet_gate, sol))
        note(f"정답 {mid} 끝")
        return {"full": full, "prefix": prefixes}

    gold = dict(zip(cases, await asyncio.gather(*(gold_of(m) for m in cases)), strict=True))
    if gold_only:
        print(out)
        return

    async def predict(mid: str, role: str) -> dict[str, Any]:
        lines, spans, items = cases[mid]
        model = models[role]
        async with codex_gate:
            mark = lambda name: step.set({"meeting": mid, "role": role, "step": name})  # noqa: E731
            mark("link-L1")
            l1 = await run_link("L1", model, items, lines, policy)
            mark("link-L2")
            l2 = await run_link("L2", model, items, lines, policy)
            mark("link-L1-full")
            lfull = await run_link("L1-full", model, items, lines, policy)
            c2 = await assign(
                Timed(CodexRegistry(*ROLES[role]).chat_model(None)), items, lines, (), policy
            )
            busy = {l1.batch_index[max(i.lines)] for i in items}
            mark("drift")
            drift = await run_drift(model, lines, l1, busy)
            inj_batches = {l1.batch_index[x] for a, b in spans for x in range(a, b)}
            mark("drift-gateless")
            gateless = await run_drift(
                model, lines, l1, set(range(len(l1.batch_index))) - inj_batches
            )
            mark("settle-F0")
            f0 = await settle("F0", model, items, lines, None)
            mark("settle-F1")
            f1 = await settle("F1", model, items, lines, l1.final)
            mark("settle-F2")
            f2 = await settle("F2", model, items, lines, l1.final)
        note(f"예측 {mid} {role} 끝")
        return {
            "L1": l1,
            "L2": l2,
            "L1-full": lfull,
            "C2": c2,
            "drift": drift,
            "drift_gateless": gateless,
            "F0": f0,
            "F1": f1,
            "F2": f2,
        }

    keys = [(m, r) for m in cases for r in roles]
    preds = dict(zip(keys, await asyncio.gather(*(predict(m, r) for m, r in keys)), strict=True))
    (out / "traces.jsonl").write_text(
        "".join(json.dumps(t, ensure_ascii=False) + "\n" for t in TRACES), "utf-8"
    )
    (out / "preds.pkl").write_bytes(
        pickle.dumps(preds)
    )  # 흐름 단서·답 읽기를 호출 없이 다시 계산하려고 원본을 남김
    judged = await _judge_all(cases, preds, keys, sonnet_gate, sol)
    rows = report.score_all(cases, gold, preds, judged, keys)
    (out / "records.json").write_text(json.dumps(rows, ensure_ascii=False, default=str), "utf-8")
    (out / "report.md").write_text(report.render(tag, rows), "utf-8")
    print(out)


async def _judge_all(
    cases: dict[str, Any],
    preds: dict[tuple[str, str], Any],
    keys: Sequence[tuple[str, str]],
    gate: asyncio.Semaphore,
    sol: Codex,
) -> dict[str, Any]:
    import random

    edge_items, pair_items, title_items, alert_items = [], [], [], []
    for mid, (lines, _spans, items) in cases.items():
        by_id = {i.id: i for i in items}
        for a, kind, b in score.candidate_pairs(items, mid):
            pair_items.append(
                {"id": f"{mid}|{a}|{kind}|{b}", "text": _pair_text(by_id[a], kind, by_id[b], lines)}
            )
    for mid, role in keys:
        lines, spans, items = cases[mid]
        by_id = {i.id: i for i in items}
        p = preds[(mid, role)]
        for cond in ("L1", "L2", "L1-full"):
            edges = p[cond].final.edges
            rng = random.Random(f"{mid}{role}{cond}")  # noqa: S311 - 재현되는 표본
            for s, t, d in rng.sample(edges, min(EDGE_SAMPLE, len(edges))):
                edge_items.append(
                    {"id": f"{mid}|{s}|{t}|{d}", "text": _edge_text(by_id[s], t, by_id[d], lines)}
                )
        for cond in ("F0", "F1", "F2"):
            st = p[cond]
            for aid, title in st.agendas.items():
                members = [by_id[x] for x, a in st.members.items() if a == aid][:5]
                title_items.append({"id": f"{mid}|{title}", "text": _title_text(title, members)})
        for a in sorted({x.start for x in (*p["drift"].alerts_d0, *p["drift"].alerts_d1)}):
            alert_items.append(
                {"id": f"{mid}|{a}", "text": _alert_text(a, lines, titles_at(p["L1"], a))}
            )
    step.set({"meeting": "*", "role": "judge", "step": "judge"})
    uniq = lambda xs: list({x["id"]: x for x in xs}.values())  # noqa: E731
    results = await asyncio.gather(
        judge("edge", uniq(edge_items), gate, sol),
        judge("pair", uniq(pair_items), gate, sol),
        judge("title", uniq(title_items), gate, sol),
        judge("alert", uniq(alert_items), gate, sol),
    )
    note("판정 끝")
    return dict(zip(("edge", "pair", "title", "alert"), results, strict=True))


def ev_cited(it: Item, lines: Sequence[tuple[str, str]]) -> str:
    """요약 본문과 그 요약이 인용한 발화(마지막 셋)입니다. 생성 입력과 같은 발화를 판정자도 봅니다."""
    cited = "\n".join(
        f"    [{lines[k][0]}] {focus(lines[k][1], it.content)}"
        for k in sorted(it.lines)[-3:]
        if k < len(lines)
    )
    return f"({it.kind}) {it.content}\n    인용 발화\n{cited}"


def edge_text_cited(src: Item, kind: str, dst: Item, lines: Sequence[tuple[str, str]]) -> str:
    return f"관계 {kind}: 출발 → 도착\n  출발 {ev_cited(src, lines)}\n  도착 {ev_cited(dst, lines)}"


def _ev(it: Item, lines: Sequence[tuple[str, str]]) -> str:
    at = max(it.lines)
    window = "\n".join(
        f"    {'▶' if k == at else ' '} [{s}] {t[:160]}"
        for k, (s, t) in enumerate(lines)
        if at - 2 <= k <= at
    )  # 근거 발화와 그 앞 두 줄입니다. 앞 문장을 받아 쓰는 발화를 판정자가 읽을 수 있게 합니다
    return f"({it.kind}) {it.content}\n    근거 전사 (▶ 근거 줄)\n{window}"


def _edge_text(src: Item, kind: str, dst: Item, lines: Sequence[tuple[str, str]]) -> str:
    return f"관계 {kind}: 출발 → 도착\n  출발 {_ev(src, lines)}\n  도착 {_ev(dst, lines)}"


def _pair_text(src: Item, kind: str, dst: Item, lines: Sequence[tuple[str, str]]) -> str:
    return f"관계 {kind} 가 출발 → 도착으로 성립하는가\n  출발 {_ev(src, lines)}\n  도착 {_ev(dst, lines)}"


def _title_text(title: str, members: Sequence[Item]) -> str:
    return f"안건 제목: {title}\n  소속 요약:\n" + "\n".join(
        f"  - ({m.kind}) {m.content}" for m in members
    )


def _alert_text(at: int, lines: Sequence[tuple[str, str]], titles: Sequence[str]) -> str:
    """판정자도 실시간 노드와 같은 목적 단서(회의 첫머리·그때까지의 안건)를 봅니다. 목적을 가릴 수 없으면 NOT 대신
    판정 지시문이 정한 대로 둘이 갈려 불합의로 남습니다."""
    window = lines[max(0, at - 3) : at + 10]
    head = "\n".join(f"  [{s}] {sentence_cut(t)}" for s, t in opening(lines, at))
    return (
        f"회의 첫머리(목적의 단서):\n{head}\n핵심 안건: {' · '.join(titles) or '(아직 없음)'}\n"
        "알림이 울린 줄은 ▶ 표시입니다\n"
    ) + "\n".join(
        f"{'▶' if max(0, at - 3) + k == at else ' '} [{s}] {t[:160]}"
        for k, (s, t) in enumerate(window)
    )


if __name__ == "__main__":
    main()
