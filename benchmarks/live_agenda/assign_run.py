"""안건 소속 조건 한 회차입니다. 기준선 회차의 주입 전사·Sonnet 기준·기록자 구간을 그대로 쓰고, 같은 요약으로
네 조건을 잽니다 — 구간 파생(기록자 구간에서), 실시간(관계 흐름의 붙이기·묶기·기다리기), 배치(회의 뒤 전사
전체로 처음부터), 배치이어(실시간 결과를 받아 회의 뒤 확정).

    uv run python -m benchmarks.live_agenda.assign_run --base <기준선 회차 폴더> --tag assign-r1
"""

import argparse
import asyncio
import json
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from benchmarks.live_agenda import batch
from benchmarks.live_agenda.assign import PROMPT, Promotion, assign
from benchmarks.live_agenda.criteria import assign_criteria, valid_meetings
from benchmarks.live_agenda.membership import accuracy, by_case, derived_members
from benchmarks.live_agenda.run import HOME, ROLES, build_cases
from benchmarks.live_agenda.timed import Timed, note
from benchmarks.meeting_links.codex import CodexRegistry


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--roles", default="s,t")
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--promote-min", type=int, default=Promotion().promote_min)
    parser.add_argument("--min-rounds", type=int, default=Promotion().min_rounds)
    parser.add_argument("--lifespan", type=int, default=Promotion().lifespan)
    args = parser.parse_args()
    policy = Promotion(args.promote_min, args.min_rounds, args.lifespan)
    asyncio.run(_run(Path(args.base), args.tag, args.roles.split(","), args.concurrency, policy))


async def _run(
    base: Path, tag: str, roles: Sequence[str], concurrency: int, policy: Promotion
) -> None:
    out = HOME / "runs" / f"{time.strftime('%Y%m%d-%H%M%S')}-{tag}"
    out.mkdir(parents=True)
    (out / "assign.md").write_text(PROMPT, "utf-8")
    (out / "batch.md").write_text(batch.PROMPT, "utf-8")
    (out / "policy.json").write_text(
        json.dumps(
            {
                "promote_min": policy.promote_min,
                "min_rounds": policy.min_rounds,
                "lifespan": policy.lifespan,
            }
        ),
        "utf-8",
    )
    rows = [json.loads(line) for line in (base / "records.jsonl").read_text("utf-8").splitlines()]
    refs = {r["meeting"]: r for r in rows if r["role"] == "ref" and not r.get("failed")}
    cases = build_cases(list(refs))
    for mid, (_, spans, _) in cases.items():
        if spans != [tuple(s) for s in refs[mid]["spans"]]:
            raise SystemExit(f"{mid}: 주입이 기준선 회차와 다릅니다")
    gate = asyncio.Semaphore(concurrency)
    models = {r: Timed(CodexRegistry(*ROLES[r]).chat_model(None)) for r in roles}

    async def one(mid: str, role: str) -> list[dict[str, Any]]:
        lines, _, items = cases[mid]
        gold, at = _gold(refs[mid]["members"]), {i.id: max(i.lines) for i in items}
        planned: list[
            str
        ] = []  # 실험 데이터엔 회의 전 사전 안건이 없음. 기준이 정한 제목을 주면 미래 정보가 샘
        async with gate:
            live = await assign(models[role], items, lines, planned, policy)
        async with gate:
            scratch, inherited = await asyncio.gather(
                batch.settle(models[role], items, lines),
                batch.settle(models[role], items, lines, (live.agendas, live.members)),
            )
        note(f"소속 {mid} {role} 끝")
        live_row = _row(mid, f"{role}-실시간", live.members, gold, at)
        live_row.update(
            calls=live.calls,
            failures=live.failures,
            agendas=live.agendas,
            planned=live.planned,
            answers=live.answers,
            latency=live.latency,
        )
        made = []
        for name, got in (("배치", scratch), ("배치이어", inherited)):
            row = _row(mid, f"{role}-{name}", got.members, gold, at)
            row.update(agendas=got.agendas, failures=int(got.failed))
            made.append(row)
        return [live_row, *made]

    results = await asyncio.gather(*(one(m, r) for m in cases for r in roles))
    report = [row for rows_ in results for row in rows_]
    validity = valid_meetings(rows)
    for mid, (_, _, items) in cases.items():
        at = {i.id: max(i.lines) for i in items}
        for r in rows:
            if r["meeting"] == mid and r["role"] in roles:
                report.append(
                    _row(
                        mid,
                        f"{r['role']}-구간",
                        derived_members(r["labels"], at),
                        _gold(refs[mid]["members"]),
                        at,
                    )
                )
    for row in report:
        row["invalid"] = validity.get(row["meeting"], "기준 없음")
    with (out / "records.jsonl").open("w", encoding="utf-8") as f:
        for row in report:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    (out / "report.md").write_text(_report(tag, base.name, report), "utf-8")
    print(out)


def _gold(members: dict[str, int | None]) -> dict[str, int | None]:
    """주입한 다른 회의 조각에서 나온 요약은 정의상 안건 밖입니다. 기준이 그 줄을 앞뒤 안건에 흡수해도 따르지 않습니다."""
    return {pid: (None if pid.startswith("inj:") else agenda) for pid, agenda in members.items()}


def _row(
    mid: str,
    cond: str,
    members: dict[str, int | None],
    gold: dict[str, int | None],
    at: dict[str, int],
) -> dict[str, Any]:
    hits, total, pred_agendas, gold_agendas = accuracy(members, gold)
    outside = sum(1 for v in members.values() if v is None)
    gold_outside = sum(1 for v in gold.values() if v is None)
    both_outside = sum(1 for pid, v in members.items() if v is None and gold[pid] is None)
    return {
        "meeting": mid,
        "cond": cond,
        "hits": hits,
        "total": total,
        "pred_agendas": pred_agendas,
        "gold_agendas": gold_agendas,
        "outside": outside,
        "gold_outside": gold_outside,
        "both_outside": both_outside,
        "cases": by_case(members, gold, at),
        "members": members,
    }


def _report(tag: str, base: str, rows: Sequence[dict[str, Any]]) -> str:
    out = [
        f"# {tag} (기준선 {base})",
        "",
        "| 회의 | 조건 | 소속 일치 | 예측 안건 | 기준 안건 | 안건 밖 | 실패 |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in sorted(rows, key=lambda r: (r["meeting"], r["cond"])):
        out.append(
            f"| {r['meeting']} | {r['cond']} | {r['hits']}/{r['total']} | {r['pred_agendas']} | {r['gold_agendas']} "
            f"| {r['outside']} | {r.get('failures', '-')} |"
        )
    out += ["", "## 성공 기준", "", assign_criteria(rows), "## 합계", ""]
    for cond in sorted({r["cond"] for r in rows}):
        mine = [r for r in rows if r["cond"] == cond]
        hits, total = sum(r["hits"] for r in mine), sum(r["total"] for r in mine)
        ratio = sum(r["pred_agendas"] for r in mine) / max(1, sum(r["gold_agendas"] for r in mine))
        out.append(
            f"- {cond}: 소속 일치 {hits}/{total} ({hits / max(1, total):.0%}) · 안건 수 비 {ratio:.2f}"
        )
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    main()
