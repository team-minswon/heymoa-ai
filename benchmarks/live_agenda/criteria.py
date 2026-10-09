"""벤치마크 성공 기준입니다. 회차 기록(records.jsonl)의 줄 라벨에서 다시 세어 기준마다 달성 여부를 냅니다.

    uv run python -m benchmarks.live_agenda.criteria <회차 폴더>

비율은 윌슨 95% 구간을 같이 봅니다. 점추정이 목표를 넘으면 「달성」, 구간 끝까지 넘으면 「확정」입니다.
기준(Sonnet)이 주입을 못 잡으면 데이터나 기준이 틀린 것이라 그 회차의 판정 전체를 「무효」로 둡니다.
"""

import json
import math
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from benchmarks.live_agenda import metrics
from benchmarks.live_agenda.membership import CASES

__all__ = ["track_criteria", "assign_criteria"]

INJECTION_RECALL = 0.9
RETURN_RATE = 0.9
WF1_MARGIN = 0.2
BOR_RANGE = (0.7, 1.5)
DRIFT_ABS_ERROR = 0.05
DRIFT_PRECISION = 0.7
FAILURE_RATE = 0.01
MEMBERSHIP = 0.85
AGENDA_RATIO = (0.7, 1.5)
REFERENCE_GATE = 0.9


def wilson(k: int, n: int) -> tuple[float, float]:
    if n == 0:
        return 0.0, 1.0
    p, z = k / n, 1.96
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return centre - half, centre + half


def track_criteria(rows: Sequence[dict[str, Any]]) -> str:
    refs = {r["meeting"]: r for r in rows if r["role"] == "ref" and not r.get("failed")}
    rk, rn = _injected(refs.values())
    gate = rn > 0 and rk / rn >= REFERENCE_GATE
    out = [
        f"기준 유효성(Sonnet 주입 재현율 ≥ {REFERENCE_GATE:.0%}): {rk}/{rn} → {'통과' if gate else '**무효 — 판정하지 않음**'}",
        "",
    ]
    cells = [
        _track_cells([r for r in rows if r["role"] == role and r["meeting"] in refs], refs)
        for role in _roles(rows)
    ]
    return "\n".join(out + _table(_roles(rows), cells)) + "\n"


def _track_cells(
    mine: Sequence[dict[str, Any]], refs: dict[str, dict[str, Any]]
) -> dict[str, tuple[str, str]]:
    caught, total = _injected(mine)
    returned = returnable = 0
    wf, rnd, bor, err, both, pred, calls, fails = [], [], [], [], 0, 0, 0, 0
    for r in mine:
        _, _, ret, retn = metrics.injection(r["labels"], r["spans"])
        returned, returnable = returned + ret, returnable + retn
        ref = refs[r["meeting"]]
        a, b = _original(r["labels"], r["spans"]), _original(ref["labels"], r["spans"])
        pb, gb = metrics.boundaries(a), metrics.boundaries(b)
        if gb:
            wf.append(metrics.window_f1(pb, gb) or 0.0)
            rnd.append(metrics.random_wf1(gb, len(b), r["meeting"]) or 0.0)
            bor.append(len(pb) / len(gb))
        err.append(abs(metrics.drift_rate(a) - metrics.drift_rate(b)))
        both += sum(1 for x, y in zip(a, b, strict=True) if x == y == metrics.DRIFT)
        pred += a.count(metrics.DRIFT)
        calls, fails = calls + r.get("calls", 0), fails + r.get("failures", 0)
    mean = lambda xs: sum(xs) / len(xs) if xs else float("nan")  # noqa: E731
    return {
        "이탈 주입 재현율": _ratio(caught, total, INJECTION_RECALL, f"≥ {INJECTION_RECALL:.0%}"),
        "잡은 뒤 복귀": _ratio(returned, returnable, RETURN_RATE, f"≥ {RETURN_RATE:.0%}"),
        "경계 W-F1 − 무작위": _value(
            mean(wf) - mean(rnd),
            mean(wf) - mean(rnd) >= WF1_MARGIN,
            f"≥ +{WF1_MARGIN}",
            f"{mean(wf):.2f}−{mean(rnd):.2f}",
        ),
        "경계 밀도 비(BOR)": _value(
            mean(bor), BOR_RANGE[0] <= mean(bor) <= BOR_RANGE[1], f"{BOR_RANGE[0]}~{BOR_RANGE[1]}"
        ),
        "이탈률 오차 평균": _value(
            mean(err), mean(err) <= DRIFT_ABS_ERROR, f"≤ {DRIFT_ABS_ERROR:.0%}p", pct=True
        ),
        "이탈 줄 정밀도": _ratio(both, pred, DRIFT_PRECISION, f"≥ {DRIFT_PRECISION:.0%}"),
        "호출 실패율": _value(
            fails / calls if calls else 0.0,
            (fails / calls if calls else 0.0) <= FAILURE_RATE,
            f"≤ {FAILURE_RATE:.0%}",
            pct=True,
        ),
    }


def assign_criteria(rows: Sequence[dict[str, Any]]) -> str:
    conds = sorted({r["cond"] for r in rows})
    cells = []
    for cond in conds:
        mine = [r for r in rows if r["cond"] == cond]
        hits, total = sum(r["hits"] for r in mine), sum(r["total"] for r in mine)
        ratio = sum(r["pred_agendas"] for r in mine) / max(1, sum(r["gold_agendas"] for r in mine))
        cell = {
            "소속 일치율": _ratio(hits, total, MEMBERSHIP, f"≥ {MEMBERSHIP:.0%}"),
            "안건 수 비": _value(
                ratio,
                AGENDA_RATIO[0] <= ratio <= AGENDA_RATIO[1],
                f"{AGENDA_RATIO[0]}~{AGENDA_RATIO[1]}",
            ),
        }
        for case in CASES:
            k = sum(r["cases"][case][0] for r in mine)
            n = sum(r["cases"][case][1] for r in mine)
            cell[f"· {case}"] = _ratio(k, n, MEMBERSHIP, f"≥ {MEMBERSHIP:.0%}")
        cells.append(cell)
    return "\n".join(_table(conds, cells)) + "\n"


def _roles(rows: Sequence[dict[str, Any]]) -> list[str]:
    return [r for r in ("s", "t") if any(row["role"] == r for row in rows)]


def _injected(rows: Any) -> tuple[int, int]:
    pairs = [metrics.injection(r["labels"], r["spans"])[:2] for r in rows]
    return sum(k for k, _ in pairs), sum(n for _, n in pairs)


def _original(labels: Sequence[int], spans: Sequence[Sequence[int]]) -> list[int]:
    inside = {i for a, b in spans for i in range(a, b)}
    return [x for i, x in enumerate(labels) if i not in inside]


def _ratio(k: int, n: int, target: float, goal: str) -> tuple[str, str]:
    if n == 0:
        return goal, "-"
    low, _ = wilson(k, n)
    mark = "✓✓ 확정" if low >= target else ("✓ 달성" if k / n >= target else "✗ 미달")
    return goal, f"{k}/{n} ({k / n:.0%}, 하한 {low:.0%}) {mark}"


def _value(
    x: float, ok: bool, goal: str, shown: str | None = None, pct: bool = False
) -> tuple[str, str]:
    text = shown or (f"{x:.1%}" if pct else f"{x:.2f}")
    return goal, f"{text} {'✓ 달성' if ok else '✗ 미달'}"


def _table(columns: Sequence[str], cells: Sequence[dict[str, tuple[str, str]]]) -> list[str]:
    out = ["| 기준 | 목표 | " + " | ".join(columns) + " |", "|---|---|" + "---|" * len(columns)]
    for name in cells[0] if cells else ():
        out.append(
            f"| {name} | {cells[0][name][0]} | " + " | ".join(c[name][1] for c in cells) + " |"
        )
    return out


def main() -> None:
    folder = Path(sys.argv[1])
    rows = [json.loads(line) for line in (folder / "records.jsonl").read_text("utf-8").splitlines()]
    print(assign_criteria(rows) if rows and "cond" in rows[0] else track_criteria(rows))


if __name__ == "__main__":
    main()
