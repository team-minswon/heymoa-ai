"""채점 결과를 회의·역할·조건별 행으로 모으고, 설계 v2 10절의 구성요소별 판정 표를 그립니다."""

import math
import statistics
from collections.abc import Sequence
from typing import Any

from benchmarks.live_agenda.v2 import score

__all__ = ["render", "score_all"]

MEMBERSHIP_ABS = 0.80
AGREEMENT_MIN = 0.70
NONINFERIOR = -0.03
BAND_MIN = 0.70
EDGE_WRONG = 0.10
EDGE_NOISE = 0.20
PAIR_MISS = 0.30
INJ_RECALL = 0.80
ALERT_PRECISION = 0.85
FALSE_ALERTS = 0.5
COST_UNITS = 3.0
DELAY_BATCHES = 8
"""첫 띠까지 묶음 수의 중앙값 상한입니다(묶음 15줄 ≈ 15초라 약 2분)."""
CALL_SECONDS = 60


def score_all(
    cases: dict[str, Any],
    gold: dict[str, Any],
    preds: dict[Any, Any],
    judged: dict[str, Any],
    keys: Sequence[Any],
) -> list[dict[str, Any]]:
    rows = []
    for mid, role in keys:
        lines, spans, items = cases[mid]
        by_id = {i.id: i for i in items}
        refs = gold[mid]["full"]
        g, agreed = score.agreed_members(refs, items)
        gold_agendas = len(refs[0].agendas) if refs and refs[0] else 0
        p = preds[(mid, role)]
        row: dict[str, Any] = {
            "meeting": mid,
            "role": role,
            "summaries": len([i for i in items if not i.id.startswith("inj:")]),
            "agreed": len(agreed),
            "items": len(items),
        }
        for cond in ("L1", "L2", "C2", "F0", "F1", "F2"):
            members = p[cond].final.members if cond in ("L1", "L2") else p[cond].members
            full = {i.id: members.get(i.id) for i in items}
            row[cond] = score.membership_scores(full, g, agreed, gold_agendas)
        for cond in ("L1", "L2"):
            run = p[cond]
            row[cond]["band"] = {}
            for frac, (upto, pair) in gold[mid]["prefix"].items():
                snap = [s for u, s in run.snapshots if u < upto]
                pred_band = score.band(snap[-1].members, by_id, upto) if snap else [0] * upto
                row[cond]["band"][f"{frac:.2f}"] = score.band_scores(
                    pred_band, score.prefix_gold(pair, upto)
                )
            row[cond]["edges"] = _edges(mid, run.final.edges, judged["edge"])
            row[cond]["pairs"] = _pairs(mid, run.final.edges, items, judged["pair"])
            row[cond]["delay"] = score.first_display_delay(run.snapshots, g, agreed, by_id)
            row[cond]["seconds"] = sorted(run.seconds)
            row[cond]["cost"] = {
                "calls": run.calls,
                "tokens_in": run.tokens_in,
                "tokens_out": run.tokens_out,
                "shared_prefix": run.shared_prefix,
                "parse_failures": run.parse_failures,
                "field_failures": run.field_failures,
            }
        row["F0"]["cost"] = {"tokens_in": p["F0"].tokens_in}
        row["F1"]["cost"] = {"tokens_in": p["F1"].tokens_in}
        row["F2"]["cost"] = {"tokens_in": p["F2"].tokens_in}
        for cond in ("F0", "F1", "F2"):
            row[cond]["titles"] = _titles(mid, p[cond].agendas, judged["title"])
        d = p["drift"]
        for cond, alerts in (("D0", d.alerts_d0), ("D1", d.alerts_d1)):
            ask, inside, dup = score.alert_items(alerts, spans)
            right = sum(1 for a in ask if _both(judged["alert"].get(f"{mid}|{a}", {}), "DRIFT"))
            wrong = sum(1 for a in ask if _either(judged["alert"].get(f"{mid}|{a}", {}), "NOT"))
            row[cond] = {
                "alerts": len(alerts),
                "inside": inside,
                "duplicates": dup,
                "spans": len(spans),
                "right": inside + right,
                "wrong": wrong,
                "unconfirmed": d.unconfirmed if cond == "D1" else 0,
                "calls": d.calls,
                "failures": d.failures,
            }
        rows.append(row)
    return rows


def _both(j: dict[str, Any], grade: str) -> bool:
    return len(j) == 2 and all(v["grade"] == grade for v in j.values())


def _either(j: dict[str, Any], grade: str) -> bool:
    return any(v["grade"] == grade for v in j.values())


def _edges(
    mid: str, edges: Sequence[tuple[str, str, str]], judged: dict[str, Any]
) -> dict[str, int]:
    out = {"judged": 0, "right": 0, "noise": 0, "wrong": 0, "unsure": 0, "total": len(edges)}
    for s, t, d in edges:
        j = judged.get(f"{mid}|{s}|{t}|{d}")
        if j is None:
            continue
        out["judged"] += 1
        grades = [v["grade"] for v in j.values()]
        if "WRONG" in grades:
            out["wrong"] += 1
        elif len(grades) == 2 and all(g == "NOISE" for g in grades):
            out["noise"] += 1
        elif len(grades) == 2 and all(g in ("MUST", "USEFUL") for g in grades):
            out["right"] += 1
        else:
            out["unsure"] += 1
    return out


def _pairs(
    mid: str, edges: Sequence[tuple[str, str, str]], items: Sequence[Any], judged: dict[str, Any]
) -> dict[str, int]:
    have = set(edges)
    out = {"candidates": 0, "positive": 0, "missed": 0, "disagree": 0}
    for a, kind, b in score.candidate_pairs(items, mid):
        j = judged.get(f"{mid}|{a}|{kind}|{b}", {})
        out["candidates"] += 1
        if _both(j, "YES"):
            out["positive"] += 1
            out["missed"] += (a, kind, b) not in have
        elif len(j) == 2 and not _both(j, "NO"):
            out["disagree"] += 1
    return out


def _titles(mid: str, agendas: dict[int, str], judged: dict[str, Any]) -> dict[str, int]:
    bad = sum(1 for t in agendas.values() if _either(judged.get(f"{mid}|{t}", {}), "BAD"))
    return {"n": len(agendas), "bad": bad}


def _mean(xs: Sequence[float]) -> float:
    return sum(xs) / len(xs) if xs else math.nan


def _t_interval(xs: Sequence[float]) -> tuple[float, float]:
    """회의별 값의 평균과 95% t 구간(자유도 n−1)입니다."""
    n = len(xs)
    if n < 2:
        return (math.nan, math.nan)
    t = {
        2: 12.71,
        3: 4.30,
        4: 3.18,
        5: 2.78,
        6: 2.57,
        7: 2.45,
        8: 2.36,
        9: 2.31,
        10: 2.26,
        11: 2.23,
        12: 2.20,
    }.get(n, 2.0)
    half = t * statistics.stdev(xs) / math.sqrt(n)
    return (_mean(xs) - half, _mean(xs) + half)


def _acc(row: dict[str, Any], cond: str) -> float | None:
    m = row[cond]
    return m["hit"] / m["n"] if m["n"] else None


def render(tag: str, rows: Sequence[dict[str, Any]]) -> str:
    out = [f"# {tag} — 설계 v2 1단계", ""]
    for role in sorted({r["role"] for r in rows}):
        rs = [r for r in rows if r["role"] == role]
        out += [f"## {role}", ""] + _section(rs) + [""]
    return "\n".join(out) + "\n"


def _section(rs: Sequence[dict[str, Any]]) -> list[str]:
    agree = sum(r["agreed"] for r in rs) / max(1, sum(r["items"] for r in rs))
    lines = [
        f"정답 합의율(요약): {agree:.0%} · 회의 {len(rs)}",
        "",
        "| 조건 | 소속(회의 평균) | 95% 구간 | 안건 수 비 | 분할 | 병합 | 안건 밖 재현 | 안건 밖 정밀 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for cond in ("F0", "F1", "F2", "L1", "L2", "C2"):
        accs = [a for a in (_acc(r, cond) for r in rs) if a is not None]
        lo, hi = _t_interval(accs)
        ratio = [r[cond]["agenda_ratio"] for r in rs if r[cond]["agenda_ratio"] is not None]
        orec = sum(r[cond]["outside_hit"] for r in rs) / max(
            1, sum(r[cond]["outside_gold"] for r in rs)
        )
        opre = sum(r[cond]["outside_hit"] for r in rs) / max(
            1, sum(r[cond]["outside_pred"] for r in rs)
        )
        lines.append(
            f"| {cond} | {_mean(accs):.0%} | {lo:.0%}~{hi:.0%} | {_mean(ratio):.2f} | {sum(r[cond]['split'] for r in rs)} "
            f"| {sum(r[cond]['merge'] for r in rs)} | {orec:.0%} | {opre:.0%} |"
        )
    lines += [
        "",
        "| 회의 중 | 띠 2/3 재현 | 띠 2/3 정밀 | 간선 틀림 | 간선 잡음 | 필수 누락 | 호출 | 입력 토큰 | 앞부분 공유 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for cond in ("L1", "L2"):
        b = [r[cond]["band"].get("0.67", {}) for r in rs]
        rec = sum(x.get("recall_hit", 0) for x in b) / max(1, sum(x.get("should", 0) for x in b))
        pre = sum(x.get("precision_hit", 0) for x in b) / max(1, sum(x.get("shown", 0) for x in b))
        e = [r[cond]["edges"] for r in rs]
        judged = max(1, sum(x["judged"] for x in e))
        pr = [r[cond]["pairs"] for r in rs]
        miss = sum(x["missed"] for x in pr) / max(1, sum(x["positive"] for x in pr))
        c = [r[cond]["cost"] for r in rs]
        tin = sum(x["tokens_in"] for x in c)
        lines.append(
            f"| {cond} | {rec:.0%} | {pre:.0%} | {sum(x['wrong'] for x in e) / judged:.0%} | {sum(x['noise'] for x in e) / judged:.0%} "
            f"| {miss:.0%} | {sum(x['calls'] for x in c)} | {tin} | {sum(x['shared_prefix'] for x in c) / max(1, tin):.0%} |"
        )
    lines += [
        "",
        "| 이탈 | 주입 재현 | 알림 정밀 | 회의당 틀린 알림 | 중복 | 확인 기회 없음 |",
        "|---|---|---|---|---|---|",
    ]
    for cond in ("D0", "D1"):
        d = [r[cond] for r in rs]
        lines.append(
            f"| {cond} | {sum(x['inside'] for x in d)}/{sum(x['spans'] for x in d)} | {sum(x['right'] for x in d)}/{sum(x['right'] + x['wrong'] for x in d)} "
            f"| {sum(x['wrong'] for x in d) / len(d):.2f} | {sum(x['duplicates'] for x in d)} | {sum(x['unconfirmed'] for x in d)} |"
        )
    f0_cost = sum(r["F0"]["cost"]["tokens_in"] for r in rs)
    l1_cost = sum(r["L1"]["cost"]["tokens_in"] for r in rs) + f0_cost
    lines += [
        "",
        f"비용(입력 토큰, F0 한 번 = 1단위): L1 + F0 = {l1_cost / max(1, f0_cost):.2f}단위 · 캐시 적중 미측정",
        "",
    ]
    lines += _verdicts(rs, agree)
    return lines


def _verdicts(rs: Sequence[dict[str, Any]], agree: float) -> list[str]:
    def diff(cond: str, base: str) -> tuple[float, float]:
        xs = [
            a - b
            for r in rs
            if (a := _acc(r, cond)) is not None and (b := _acc(r, base)) is not None
        ]
        return _t_interval(xs)

    def mean_acc(cond: str) -> float:
        return _mean([a for a in (_acc(r, cond) for r in rs) if a is not None])

    out = ["| 구성요소 | 판정 | 근거 |", "|---|---|---|"]
    ok_f0 = mean_acc("F0") >= MEMBERSHIP_ABS and agree >= AGREEMENT_MIN
    out.append(
        f"| 회의 뒤 F0 | {_word(ok_f0)} | 소속 {mean_acc('F0'):.0%}(≥80%) · 합의율 {agree:.0%}(≥70%) |"
    )
    for cond in ("F1", "F2"):
        lo, _ = diff(cond, "F0")
        ok = ok_f0 and mean_acc(cond) >= MEMBERSHIP_ABS and lo > NONINFERIOR
        out.append(
            f"| 회의 뒤 {cond} | {_word(ok)} | 소속 {mean_acc(cond):.0%} · F0 대비 차이 하한 {lo:+.1%}(> −3%p) |"
        )
    for cond in ("L1", "L2"):
        b = [r[cond]["band"].get("0.67", {}) for r in rs]
        rec = sum(x.get("recall_hit", 0) for x in b) / max(1, sum(x.get("should", 0) for x in b))
        pre = sum(x.get("precision_hit", 0) for x in b) / max(1, sum(x.get("shown", 0) for x in b))
        e = [r[cond]["edges"] for r in rs]
        judged = sum(x["judged"] for x in e)
        wrong = sum(x["wrong"] for x in e) / judged if judged else math.nan
        noise = sum(x["noise"] for x in e) / judged if judged else math.nan
        pr = [r[cond]["pairs"] for r in rs]
        pos = sum(x["positive"] for x in pr)
        miss = sum(x["missed"] for x in pr) / pos if pos else math.nan
        delays = [d for r in rs for d in r[cond]["delay"]]
        secs = sorted(s for r in rs for s in r[cond]["seconds"])
        p95 = secs[int(0.95 * (len(secs) - 1))] if secs else math.nan
        med = statistics.median(delays) if delays else math.nan
        conds = [
            rec >= BAND_MIN,
            pre >= BAND_MIN,
            wrong < EDGE_WRONG,
            noise <= EDGE_NOISE,
            miss <= PAIR_MISS,
            med <= DELAY_BATCHES,
            p95 <= CALL_SECONDS,
        ]
        if cond == "L1":
            lo, _ = diff("L1", "L2")
            conds.append(lo > NONINFERIOR)
            extra = f" · L2 대비 소속 차이 하한 {lo:+.1%}"
        else:
            extra = ""
        word = (
            "미결"
            if any(
                isinstance(x, float) and math.isnan(x)
                for x in (rec, pre, wrong, noise, miss, med, p95)
            )
            else _word(all(conds))
        )
        out.append(
            f"| 회의 중 {cond} | {word} | 띠 2/3 재현 {rec:.0%}·정밀 {pre:.0%}(≥70%) · 간선 틀림 {wrong:.0%}(<10%)·잡음 {noise:.0%}(≤20%) "
            f"· 필수 누락 {miss:.0%}(≤30%) · 첫 띠 중앙 {med}묶음(≤8) · 호출 p95 {p95:.0f}초(≤60){extra} |"
        )
    for cond in ("D0", "D1"):
        d = [r[cond] for r in rs]
        spans = sum(x["spans"] for x in d)
        judged = sum(x["right"] + x["wrong"] for x in d)
        recall = sum(x["inside"] for x in d) / spans if spans else math.nan
        precision = sum(x["right"] for x in d) / judged if judged else math.nan
        false = sum(x["wrong"] for x in d) / len(d)
        dup = sum(x["duplicates"] for x in d)
        ok = (
            recall >= INJ_RECALL
            and precision >= ALERT_PRECISION
            and false <= FALSE_ALERTS
            and dup == 0
        )
        word = "미결" if math.isnan(recall) or math.isnan(precision) else _word(ok)
        out.append(
            f"| 이탈 {cond} | {word} | 주입 재현 {recall:.0%}(≥80%) · 알림 정밀 {precision:.0%}(≥85%) · 회의당 틀린 알림 {false:.2f}(≤0.5) · 중복 {dup}(0) |"
        )
    return out


def _word(ok: bool) -> str:
    return "채택 후보" if ok else "기각"
