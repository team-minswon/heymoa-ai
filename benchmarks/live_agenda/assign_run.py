"""관계 흐름 안 안건 생성·소속 조건(C2) 한 회차입니다. 기준선 회차의 주입 전사·Sonnet 기준·기록자 구간을 그대로 쓰고,
같은 요약으로 구간 파생 소속(C0)과 관계 흐름 소속(C2)을 함께 잽니다.

    uv run python -m benchmarks.live_agenda.assign_run --base <기준선 회차 폴더> --tag assign-r1
"""

import argparse
import asyncio
import json
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from benchmarks.live_agenda.assign import PROMPT, assign
from benchmarks.live_agenda.criteria import assign_criteria
from benchmarks.live_agenda.membership import accuracy, by_case, derived_members
from benchmarks.live_agenda.run import HOME, ROLES, build_cases
from benchmarks.meeting_links.codex import CodexRegistry


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--roles", default="s,t")
    parser.add_argument("--concurrency", type=int, default=4)
    args = parser.parse_args()
    asyncio.run(_run(Path(args.base), args.tag, args.roles.split(","), args.concurrency))


async def _run(base: Path, tag: str, roles: Sequence[str], concurrency: int) -> None:
    out = HOME / "runs" / f"{time.strftime('%Y%m%d-%H%M%S')}-{tag}"
    out.mkdir(parents=True)
    (out / "assign.md").write_text(PROMPT, "utf-8")
    rows = [json.loads(line) for line in (base / "records.jsonl").read_text("utf-8").splitlines()]
    refs = {r["meeting"]: r for r in rows if r["role"] == "ref" and not r.get("failed")}
    cases = build_cases(list(refs))
    for mid, (_, spans, _) in cases.items():
        if spans != [tuple(s) for s in refs[mid]["spans"]]:
            raise SystemExit(f"{mid}: 주입이 기준선 회차와 다릅니다")
    gate = asyncio.Semaphore(concurrency)
    models = {r: CodexRegistry(*ROLES[r]).chat_model(None) for r in roles}

    async def one(mid: str, role: str) -> tuple[str, str, Any]:
        async with gate:
            planned = [refs[mid]["agendas"][str(k)] for k in refs[mid].get("planned", [])]
            return mid, role, await assign(models[role], cases[mid][2], cases[mid][0], planned)

    results = await asyncio.gather(*(one(m, r) for m in cases for r in roles))
    report = []
    for mid, (_, _, items) in cases.items():
        at = {i.id: max(i.lines) for i in items}
        gold = refs[mid]["members"]
        for r in rows:
            if r["meeting"] == mid and r["role"] in ROLES:
                report.append(
                    _row(mid, f"{r['role']}-구간", derived_members(r["labels"], at), gold, at)
                )
    for mid, role, a in results:
        at = {i.id: max(i.lines) for i in cases[mid][2]}
        row = _row(mid, f"{role}-관계", a.members, refs[mid]["members"], at)
        row.update(
            calls=a.calls,
            failures=a.failures,
            agendas=a.agendas,
            planned=a.planned,
            answers=a.answers,
        )
        report.append(row)
    with (out / "records.jsonl").open("w", encoding="utf-8") as f:
        for row in report:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    (out / "report.md").write_text(_report(tag, base.name, report), "utf-8")
    print(out)


def _row(
    mid: str,
    cond: str,
    members: dict[str, int | None],
    gold: dict[str, int | None],
    at: dict[str, int],
) -> dict[str, Any]:
    hits, total, pred_agendas, gold_agendas = accuracy(members, gold)
    outside = sum(1 for v in members.values() if v is None)
    return {
        "meeting": mid,
        "cond": cond,
        "hits": hits,
        "total": total,
        "pred_agendas": pred_agendas,
        "gold_agendas": gold_agendas,
        "outside": outside,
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
