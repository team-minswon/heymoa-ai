"""실시간 안건·이탈 실험 한 회차입니다. 회의마다 이탈을 주입하고, student·teacher 기록자와 Sonnet 기준을 맞댑니다.

    uv run python -m benchmarks.live_agenda.run --tag base-r1

결과는 `~/heymoa-experiments/live-agenda/runs/<시각>-<태그>/` 의 records.jsonl·report.md 입니다.
"""

import argparse
import asyncio
import hashlib
import json
import os
import random
import time
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from benchmarks.live_agenda import metrics
from benchmarks.live_agenda.assign import Item
from benchmarks.live_agenda.criteria import track_criteria
from benchmarks.live_agenda.reference import Reference, reference_labels
from benchmarks.live_agenda.timed import Timed, note
from benchmarks.live_agenda.tracker import PROMPT, track
from benchmarks.meeting_links.codex import CodexRegistry

HOME = Path.home() / "heymoa-experiments/live-agenda"
_SOURCE = Path.home() / "heymoa-experiments/cross-meeting-links"
MEETINGS = (
    "ES2002b",
    "IS1003b",
    "TS3003b",
    "ES2008c",
    "ES2004c",
    "ES2009c",
    "IS1007c",
    "TS3003c",
    "0RHE92RCSGVFN",
    "0RJZ9G0CBC0XG",
    "0RHCFW3PNGVF0",
    "0RT1PHHWA94ZY",
    "0RK92Z20QC0YT",
)
"""AMI 시나리오 여덟(조정용 묶음)과 운영 회의 다섯(마지막은 1,390줄 긴 회의 — 안건이 많은 경우). 확인용 묶음은 쓰지 않습니다."""
_DONORS = {
    "research": ("icsi:Bed-0", "icsi:Bed-1"),
    "design": ("ami:ES2005", "ami:ES2006", "ami:ES2007"),
}
"""이탈로 끼울 줄을 가져오는 회의입니다. 끼울 회의와 분야가 먼 쪽을 고릅니다 — 운영 회의(소프트웨어·AI 개발)에는
제품 디자인 회의(AMI)를, AMI 디자인 회의에는 언어 연구 모임(ICSI)을 끼웁니다. 운영 회의에 언어 연구 대화를 끼우면
그 회의의 곁가지로 읽혀 이탈 정답이 모호해졌습니다(10-10 데이터 점검). AMI 원천은 실험 표본에 없는 묶음입니다."""
ROLES = {"s": ("gpt-6-luna", "low"), "t": ("gpt-6-sol", "medium")}
_SPANS = ((0.35, 10), (0.7, 8))
"""(회의 안 위치, 줄 수). 위치는 회의 길이에 대한 비율이고 회의마다 조금 흔듭니다."""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tag", required=True)
    parser.add_argument("--meetings", default=",".join(MEETINGS))
    parser.add_argument("--roles", default="s,t")
    parser.add_argument("--concurrency", type=int, default=4)
    args = parser.parse_args()
    roles = [r for r in args.roles.split(",") if r in ROLES]
    asyncio.run(_run(args.tag, args.meetings.split(","), roles, args.concurrency))


async def _run(tag: str, ids: Sequence[str], roles: Sequence[str], concurrency: int) -> None:
    out = HOME / "runs" / f"{time.strftime('%Y%m%d-%H%M%S')}-{tag}"
    out.mkdir(parents=True)
    (out / "tracker.md").write_text(PROMPT, "utf-8")
    cases = build_cases(ids)
    gate, judge_gate = asyncio.Semaphore(concurrency), asyncio.Semaphore(2)
    models = {r: Timed(CodexRegistry(*ROLES[r]).chat_model(None)) for r in roles}

    votes = await asyncio.gather(
        *(
            reference_labels(cases[m][0], cases[m][2], judge_gate, vote)
            for m in cases
            for vote in (0, 1)
        )
    )
    reference = {m: votes[2 * i] for i, m in enumerate(cases)}
    second = {m: votes[2 * i + 1] for i, m in enumerate(cases)}

    async def tracked(mid: str, role: str) -> tuple[str, str, Any]:
        async with gate:
            got = await track(models[role], cases[mid][0])
            note(f"기록자 {mid} {role} 끝 (실패 {got.failures}/{got.calls})")
            return mid, role, got

    tracks = await asyncio.gather(*(tracked(m, r) for m in cases for r in roles))
    rows = [_measure(mid, role, t, cases[mid], reference[mid]) for mid, role, t in tracks]
    rows += [_measure_reference(mid, "ref", cases[mid], reference[mid]) for mid in cases]
    rows += [_measure_reference(mid, "ref2", cases[mid], second[mid]) for mid in cases]
    with (out / "records.jsonl").open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    (out / "report.md").write_text(_report(tag, rows), "utf-8")
    print(out)


Lines = list[tuple[str, str]]
Props = list[tuple[str, str, str, list[int]]]
"""(id, 종류, 본문, 근거 줄 위치 또는 sequence) 입니다."""


def build_cases(ids: Sequence[str]) -> dict[str, tuple[Lines, list[tuple[int, int]], list[Item]]]:
    """회의마다 (주입 뒤 전사, 주입 구간, 요약). 요약은 그 회의의 것(근거를 주입 뒤 위치로 옮김)과 주입한 조각의 것입니다."""
    meetings, donors, sources = _load(ids)
    proposals = _proposals(ids)
    cases = {}
    for mid, lines in meetings.items():
        field = "design" if sources[mid] == "ops" else "research"
        injected, spans, off_topic = _inject(mid, lines, donors[field])
        items = [
            Item(pid, kind, text, tuple(_shift(s - 1, spans) for s in seqs))
            for pid, kind, text, seqs in proposals[mid]
        ]
        items += [Item(pid, kind, text, tuple(at)) for pid, kind, text, at in off_topic]
        cases[mid] = (injected, spans, _repaired(items, injected) if _REPAIR else items)
    return cases


_REPAIR = bool(os.environ.get("LIVE_REPAIR_CITATIONS"))
"""켜면 요약마다 인용 줄 ±3 안에서 본문과 가장 겹치는 발화로 인용을 다시 고릅니다(명제 생성의 인용을 고쳤을 때의 상한)."""


def _repaired(items: list[Item], lines: Lines) -> list[Item]:
    def grams(t: str) -> set[str]:
        t = "".join(t.split())
        return {t[i : i + 2] for i in range(len(t) - 1)}

    out = []
    for it in items:
        body = grams(it.content)
        picks = set()
        for k in it.lines:
            near = range(max(0, k - 3), min(len(lines), k + 4))
            picks.add(max(near, key=lambda j: (len(body & grams(lines[j][1])), -abs(j - k))))
        out.append(replace(it, lines=tuple(sorted(picks))))
    return out


def _proposals(ids: Sequence[str]) -> dict[str, Props]:
    out = {}
    for path in [*(_SOURCE / "series").glob("*.json"), *(_SOURCE / "series-ops").glob("*.json")]:
        for m in json.loads(path.read_text("utf-8"))["meetings"]:
            if m["id"] in ids:
                out[m["id"]] = [(p[0], p[1], p[2], p[3]) for p in m["proposals"] if p[3]]
    return out


def _shift(index: int, spans: Sequence[tuple[int, int]]) -> int:
    """원래 전사의 줄 위치를 주입 뒤 위치로 옮깁니다. 구간은 주입 뒤 좌표로 앞에서부터 놓였습니다."""
    for start, end in spans:
        if index >= start:
            index += end - start
    return index


def _load(
    ids: Sequence[str],
) -> tuple[dict[str, Lines], dict[str, list[tuple[Lines, Props]]], dict[str, str]]:
    """회의 본문, 분야별로 이탈로 끼울 회의의 (본문, 요약), 회의마다 원천입니다."""
    meetings, sources = {}, {}
    donors: dict[str, list[tuple[Lines, Props]]] = {k: [] for k in _DONORS}
    for path in sorted(
        [*(_SOURCE / "series").glob("*.json"), *(_SOURCE / "series-ops").glob("*.json")]
    ):
        raw = json.loads(path.read_text("utf-8"))
        for m in raw["meetings"]:
            lines = [(str(sp), str(t)) for _, sp, t in m["utterances"]]
            if m["id"] in ids:
                meetings[m["id"]] = lines
                sources[m["id"]] = raw["source"]
            for field, series in _DONORS.items():
                if raw["id"] in series:
                    donors[field].append(
                        (lines, [(p[0], p[1], p[2], p[3]) for p in m["proposals"]])
                    )
    missing = set(ids) - set(meetings)
    if missing:
        raise SystemExit(f"회의를 못 찾았습니다: {sorted(missing)}")
    return meetings, donors, sources


def _inject(
    mid: str, lines: Lines, donors: Sequence[tuple[Lines, Props]]
) -> tuple[Lines, list[tuple[int, int]], Props]:
    """다른 회의의 연속한 줄을 끼웁니다. 화자 이름은 이 회의의 화자로 바꿔 화자로 티가 나지 않게 합니다.

    셋째 값은 끼운 줄에서만 근거를 댄 그 회의의 요약이고, 근거는 주입 뒤 줄 위치입니다. 안건 밖이 정답인 요약입니다.
    """
    rng = random.Random(int(hashlib.sha256(mid.encode()).hexdigest(), 16))  # noqa: S311 - 회의마다 같은 주입
    speakers = sorted({s for s, _ in lines})
    out, spans, taken, props = list(lines), [], 0, []
    for where, size in _SPANS:
        (donor_lines, donor_props), start = _content_chunk(rng, donors, size)
        chunk = donor_lines[start : start + size]
        mapping = {
            s: speakers[i % len(speakers)] for i, s in enumerate(dict.fromkeys(s for s, _ in chunk))
        }
        at = int(len(lines) * where) + rng.randrange(-7, 8) + taken
        out[at:at] = [(mapping[s], t) for s, t in chunk]
        spans.append((at, at + size))
        taken += size
        props += [
            (f"inj:{pid}", kind, text, [at + q - 1 - start for q in seqs])
            for pid, kind, text, seqs in donor_props
            if seqs and all(start < q <= start + size for q in seqs)
        ]
    return out, spans, props


_CONTENT_CHARS = 12
"""이만큼 넘는 줄을 내용 있는 줄로 봅니다. 맞장구만 이어진 조각은 어느 회의에 끼워도 무관하다고 말할 수 없습니다."""


def _content_chunk(
    rng: random.Random, donors: Sequence[tuple[Lines, Props]], size: int
) -> tuple[tuple[Lines, Props], int]:
    """줄 절반 이상이 내용 있는 줄인 조각을 고릅니다. (끼울 회의, 시작 위치) 입니다."""
    while True:
        donor = donors[rng.randrange(len(donors))]
        start = rng.randrange(0, len(donor[0]) - size)
        chunk = donor[0][start : start + size]
        if sum(len(t.strip()) > _CONTENT_CHARS for _, t in chunk) * 2 >= size:
            return donor, start


def _original(labels: Sequence[int], spans: Sequence[tuple[int, int]]) -> list[int]:
    inside = {i for a, b in spans for i in range(a, b)}
    return [x for i, x in enumerate(labels) if i not in inside]


def planned_titles(ref: Reference | None) -> list[str]:
    """기준이 계획 안건으로 본 제목입니다. 운영의 사전 안건 자리를 대신합니다. 기준이 없으면 비웁니다."""
    return [] if ref is None else [ref.agendas[k] for k in sorted(ref.planned) if k in ref.agendas]


def _measure(mid: str, role: str, t: Any, case: Any, ref: Reference | None) -> dict[str, Any]:
    spans = case[1]
    labels = list(t.labels)
    row = _common(mid, role, labels, spans, frozenset(range(1, t.planned + 1)))
    row.update(
        calls=t.calls,
        failures=t.failures,
        agendas=t.agendas,
        closed=sorted(t.closed),
        planned=t.planned,
        transitions=list(t.transitions),
    )
    if ref is not None:
        mine, theirs = _original(labels, spans), _original(ref.labels, spans)
        pred, gold = metrics.boundaries(mine), metrics.boundaries(theirs)
        drift_both = sum(1 for a, b in zip(mine, theirs, strict=True) if a == b == metrics.DRIFT)
        row.update(
            wf1=metrics.window_f1(pred, gold),
            wf1_random=metrics.random_wf1(gold, len(theirs), mid),
            bor=len(pred) / len(gold) if gold else None,
            ref_drift_rate=metrics.drift_rate(theirs),
            drift_abs_err=abs(metrics.drift_rate(mine) - metrics.drift_rate(theirs)),
            drift_lines=(drift_both, mine.count(metrics.DRIFT), theirs.count(metrics.DRIFT)),
            ref_off_plan_rate=metrics.off_plan_rate(theirs, ref.planned),
        )
    return row


def _measure_reference(mid: str, role: str, case: Any, ref: Reference | None) -> dict[str, Any]:
    if ref is None:
        return {"meeting": mid, "role": role, "failed": True}
    row = _common(mid, role, list(ref.labels), case[1], ref.planned)
    row.update(agendas=ref.agendas, planned=sorted(ref.planned), members=ref.members)
    return row


def _common(
    mid: str,
    role: str,
    labels: list[int],
    spans: Sequence[tuple[int, int]],
    planned: frozenset[int],
) -> dict[str, Any]:
    original = _original(labels, spans)
    caught, total, returned, returnable = metrics.injection(labels, spans)
    return {
        "meeting": mid,
        "role": role,
        "lines": len(original),
        "labels": labels,
        "spans": list(spans),
        "inj_caught": caught,
        "inj_total": total,
        "inj_returned": returned,
        "inj_returnable": returnable,
        "drift_rate": metrics.drift_rate(original),
        "off_plan_rate": metrics.off_plan_rate(original, planned),
        "max_rolling_drift": metrics.max_rolling_drift(original),
        "boundaries": len(metrics.boundaries(original)),
    }


def _report(tag: str, rows: Sequence[dict[str, Any]]) -> str:
    lines = [
        f"# {tag}",
        "",
        "| 회의 | 자리 | 줄 | 안건(계획) | 경계 | W-F1 | 무작위 | BOR | 이탈률 | 기준 이탈률 | 최근60 최대 | 계획 밖 | 기준 계획 밖 | 주입 잡음 | 복귀 | 실패 |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in sorted(rows, key=lambda r: (r["meeting"], r["role"])):
        if r.get("failed"):
            lines.append(f"| {r['meeting']} | {r['role']} | 기준 실패 |")
            continue
        lines.append(
            "| {meeting} | {role} | {lines} | {n}({np}) | {boundaries} | {wf1} | {rnd} | {bor} | {dr:.1%} | {rdr} | {mr:.0%} "
            "| {op:.0%} | {rop} "
            "| {inj_caught}/{inj_total} | {inj_returned}/{inj_returnable} | {fail} |".format(
                **{
                    **r,
                    "n": len(r.get("agendas", {})),
                    "np": r["planned"]
                    if isinstance(r.get("planned"), int)
                    else len(r.get("planned", [])),
                    "op": r["off_plan_rate"],
                    "rop": _pct(r.get("ref_off_plan_rate")),
                    "wf1": _f(r.get("wf1")),
                    "rnd": _f(r.get("wf1_random")),
                    "bor": _f(r.get("bor")),
                    "dr": r["drift_rate"],
                    "rdr": _pct(r.get("ref_drift_rate")),
                    "mr": r["max_rolling_drift"],
                    "fail": r.get("failures", "-"),
                }
            )
        )
    lines += ["", "## 성공 기준", "", track_criteria(rows), "## 합계", ""]
    for role in ("s", "t", "ref"):
        mine = [r for r in rows if r["role"] == role and not r.get("failed")]
        if not mine:
            continue
        caught = sum(r["inj_caught"] for r in mine)
        total = sum(r["inj_total"] for r in mine)
        ret = sum(r["inj_returned"] for r in mine)
        retn = sum(r["inj_returnable"] for r in mine)
        wf = [r["wf1"] for r in mine if r.get("wf1") is not None]
        rnd = [r["wf1_random"] for r in mine if r.get("wf1_random") is not None]
        err = [r["drift_abs_err"] for r in mine if r.get("drift_abs_err") is not None]
        lines.append(
            f"- {role}: 주입 {caught}/{total} · 복귀 {ret}/{retn}"
            + (f" · W-F1 {sum(wf) / len(wf):.2f} (무작위 {sum(rnd) / len(rnd):.2f})" if wf else "")
            + (f" · 이탈률 오차 평균 {sum(err) / len(err):.1%}p" if err else "")
        )
    return "\n".join(lines) + "\n"


def _f(x: float | None) -> str:
    return "-" if x is None else f"{x:.2f}"


def _pct(x: float | None) -> str:
    return "-" if x is None else f"{x:.1%}"


if __name__ == "__main__":
    main()
