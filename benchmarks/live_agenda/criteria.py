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
from benchmarks.live_agenda.membership import CASES, accuracy

__all__ = ["track_criteria", "assign_criteria"]

INJECTION_RECALL = 0.8
RETURN_RATE = 0.9
WF1_MARGIN = 0.2
BOR_RANGE = (0.7, 1.5)
DRIFT_ABS_ERROR = 0.05
DRIFT_PRECISION = 0.85
"""진행자 알림에 쓰므로 정밀도를 재현율보다 먼저 봅니다(10-09)."""
FAILURE_RATE = 0.01
MEMBERSHIP = 0.85
AGENDA_RATIO = (0.7, 1.5)
ATTACH_GAP = 0.15
"""안 붙여서 안 틀리는 쏠림과 억지로 붙이는 쏠림을 함께 막습니다."""
OUTSIDE_PRECISION = 0.7
REFERENCE_AGREEMENT = 0.8
"""기준끼리 요약 소속이 이만큼 같아야 그 회의로 학생을 판정합니다."""


def wilson(k: int, n: int) -> tuple[float, float]:
    if n == 0:
        return 0.0, 1.0
    p, z = k / n, 1.96
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return centre - half, centre + half


def valid_meetings(rows: Sequence[dict[str, Any]]) -> dict[str, str]:
    """회의마다 기준이 믿을 만한지입니다(사유가 빈 문자열이면 유효). 두 번 물은 기준끼리 요약 소속이
    `REFERENCE_AGREEMENT` 이상 같아야 그 회의로 학생을 판정합니다.

    기준이 주입 구간을 잡는지는 보지 않습니다. 기준은 회의 전체를 핵심 안건 몇 개로 크게 나누므로 10줄짜리
    끼어든 대화를 앞뒤 안건에 흡수합니다(10-10 base4-r1, 12/24). 이탈의 정답은 심은 주입 구간이 맡습니다."""
    first = {r["meeting"]: r for r in rows if r["role"] == "ref" and not r.get("failed")}
    second = {r["meeting"]: r for r in rows if r["role"] == "ref2" and not r.get("failed")}
    out = {}
    for m, ref in first.items():
        caught, total, _, _ = metrics.injection(ref["labels"], ref["spans"])
        k, n, _, _ = accuracy(second[m]["members"], ref["members"]) if m in second else (0, 0, 0, 0)
        if n and k / n < REFERENCE_AGREEMENT:
            out[m] = f"기준끼리 소속 {k}/{n}"
        elif not n and ref["members"]:
            out[m] = "둘째 기준 없음"
        else:
            out[m] = ""
    return out


def track_criteria(rows: Sequence[dict[str, Any]]) -> str:
    validity = valid_meetings(rows)
    good = {m for m, why in validity.items() if not why}
    refs = {r["meeting"]: r for r in rows if r["role"] == "ref" and r["meeting"] in good}
    out = [
        f"판정에 쓴 회의 {len(good)}/{len(validity)}"
        + "".join(f" · {m} 뺌({why})" for m, why in sorted(validity.items()) if why),
        "",
    ]
    if len(good) * 2 < len(validity) or not good:
        return (
            "\n".join(
                [*out, "유효한 회의가 절반 미만이라 판정하지 않습니다.", "", *_agreement(rows)]
            )
            + "\n"
        )
    cells = [
        _track_cells([r for r in rows if r["role"] == role and r["meeting"] in good], refs)
        for role in _roles(rows)
    ]
    return "\n".join(out + _table(_roles(rows), cells) + ["", *_agreement(rows)]) + "\n"


def _agreement(rows: Sequence[dict[str, Any]]) -> list[str]:
    """기준을 두 번 물어 서로 얼마나 같은지입니다. 기록자 점수는 이 폭 안에서만 가릴 수 있습니다."""
    first = {r["meeting"]: r for r in rows if r["role"] == "ref" and not r.get("failed")}
    second = {r["meeting"]: r for r in rows if r["role"] == "ref2" and not r.get("failed")}
    both = sorted(set(first) & set(second))
    if not both:
        return ["기준 일치도: 둘째 기준 없음"]
    wf = [
        metrics.window_f1(
            metrics.boundaries(_original(second[m]["labels"], first[m]["spans"])),
            metrics.boundaries(_original(first[m]["labels"], first[m]["spans"])),
        )
        or 0.0
        for m in both
    ]
    hits = total = 0
    for m in both:
        k, n, _, _ = accuracy(second[m]["members"], first[m]["members"])
        hits, total = hits + k, total + n
    return [
        f"기준 일치도(Sonnet 두 번): 경계 W-F1 {sum(wf) / len(wf):.2f} · 요약 소속 {hits}/{total} "
        f"({hits / max(1, total):.0%}) — 기록자 점수가 이 값을 넘으면 기준의 흔들림 안입니다"
    ]


def _track_cells(
    mine: Sequence[dict[str, Any]], refs: dict[str, dict[str, Any]]
) -> dict[str, tuple[str, str]]:
    caught, total = _injected(mine)
    returned = returnable = 0
    wf, rnd, bor, err, both, pred, calls, fails = [], [], [], [], 0, 0, 0, 0
    alerts_right = alerts_sent = 0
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
        right, sent = metrics.alerts(r["labels"], _drift_truth(ref["labels"], r["spans"]))
        alerts_right, alerts_sent = alerts_right + right, alerts_sent + sent
        truth = _drift_truth(ref["labels"], r["spans"])
        both += sum(1 for x, y in zip(r["labels"], truth, strict=True) if x == y == metrics.DRIFT)
        pred += r["labels"].count(metrics.DRIFT)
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
        "이탈 알림 정밀도": _ratio(
            alerts_right, alerts_sent, DRIFT_PRECISION, f"≥ {DRIFT_PRECISION:.0%}"
        ),
        "회의당 틀린 알림": (
            "보고",
            f"{(alerts_sent - alerts_right) / max(1, len(mine)):.1f}",
        ),
        "계획 밖 비율": ("측정 불가", "실험 데이터에 회의 전 사전 안건이 없음"),
        "호출 실패율": _value(
            fails / calls if calls else 0.0,
            (fails / calls if calls else 0.0) <= FAILURE_RATE,
            f"≤ {FAILURE_RATE:.0%}",
            pct=True,
        ),
    }


def assign_criteria(rows: Sequence[dict[str, Any]]) -> str:
    dropped = sorted({(r["meeting"], r["invalid"]) for r in rows if r.get("invalid")})
    rows = [r for r in rows if not r.get("invalid")]
    head = "판정에서 뺀 회의: " + (" · ".join(f"{m}({why})" for m, why in dropped) or "없음")
    if not rows:
        return head + "\n\n유효한 회의가 없어 판정하지 않습니다.\n"
    conds = sorted({r["cond"] for r in rows})
    cells = []
    for cond in conds:
        mine = [r for r in rows if r["cond"] == cond]
        hits, total = sum(r["hits"] for r in mine), sum(r["total"] for r in mine)
        ratio = sum(r["pred_agendas"] for r in mine) / max(1, sum(r["gold_agendas"] for r in mine))
        attached = total - sum(r["outside"] for r in mine)
        gold_attached = total - sum(r["gold_outside"] for r in mine)
        gap = abs(attached - gold_attached) / max(1, total)
        outside = sum(r["outside"] for r in mine)
        cell = {
            "소속 일치율": _ratio(hits, total, MEMBERSHIP, f"≥ {MEMBERSHIP:.0%}"),
            "안건 수 비": _value(
                ratio,
                AGENDA_RATIO[0] <= ratio <= AGENDA_RATIO[1],
                f"{AGENDA_RATIO[0]}~{AGENDA_RATIO[1]}",
            ),
            "붙인 비율(기준과의 차)": _value(
                gap,
                gap <= ATTACH_GAP,
                f"≤ {ATTACH_GAP:.0%}p",
                f"{attached}/{total} vs {gold_attached}/{total}",
            ),
            "안건 밖 정밀도": (
                (f"≥ {OUTSIDE_PRECISION:.0%}", "해당 없음(정답에도 안건 밖이 없음)")
                if total == gold_attached and outside == 0
                else _ratio(
                    sum(r["both_outside"] for r in mine),
                    outside,
                    OUTSIDE_PRECISION,
                    f"≥ {OUTSIDE_PRECISION:.0%}",
                )
            ),
        }
        for case in CASES:
            k = sum(r["cases"][case][0] for r in mine)
            n = sum(r["cases"][case][1] for r in mine)
            cell[f"· {case}"] = (
                (f"≥ {MEMBERSHIP:.0%}", "해당 없음(정답에 이 유형이 없음)")
                if n == 0
                else _ratio(k, n, MEMBERSHIP, f"≥ {MEMBERSHIP:.0%}")
            )
        lat = [v for r in mine for v in r.get("latency", {}).values()]
        cell["승격 지연(바퀴, 평균·최대)"] = (
            "보고",
            f"{sum(lat) / len(lat):.1f} · {max(lat)}" if lat else "-",
        )
        cells.append(cell)
    return "\n".join([head, "", *_table(conds, cells)]) + "\n"


def _roles(rows: Sequence[dict[str, Any]]) -> list[str]:
    return [r for r in ("s", "t") if any(row["role"] == r for row in rows)]


def _injected(rows: Any) -> tuple[int, int]:
    pairs = [metrics.injection(r["labels"], r["spans"])[:2] for r in rows]
    return sum(k for k, _ in pairs), sum(n for _, n in pairs)


def _drift_truth(ref_labels: Sequence[int], spans: Sequence[Sequence[int]]) -> list[int]:
    """이탈 정답입니다. 기준이 그은 이탈에 심은 주입 구간을 더합니다."""
    truth = list(ref_labels)
    for a, b in spans:
        truth[a:b] = [metrics.DRIFT] * (b - a)
    return truth


def _original(labels: Sequence[int], spans: Sequence[Sequence[int]]) -> list[int]:
    inside = {i for a, b in spans for i in range(a, b)}
    return [x for i, x in enumerate(labels) if i not in inside]


def _ratio(k: int, n: int, target: float, goal: str) -> tuple[str, str]:
    if n == 0:
        return goal, "✗ 분모 없음(그 답을 한 번도 안 냄)"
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
