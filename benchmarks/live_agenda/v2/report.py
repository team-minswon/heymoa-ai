"""채점 결과를 회의·역할·조건별 행으로 모으고, 설계 v2 10절의 구성요소별 판정 표를 그립니다."""

import math
import statistics
from collections.abc import Sequence
from typing import Any

from benchmarks.live_agenda.v2 import score, windows
from benchmarks.live_agenda.v2.link import BATCH_SECONDS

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
        for cond in ("L1", "L2", "L1-full", "C2", "F0", "F1", "F2"):
            members = p[cond].final.members if cond in ("L1", "L2", "L1-full") else p[cond].members
            full = {i.id: members.get(i.id) for i in items}
            row[cond] = score.membership_scores(full, g, agreed, gold_agendas)
        for cond in ("L1", "L2", "L1-full"):
            run = p[cond]
            row[cond]["band"] = {}
            for frac, (upto, pair) in gold[mid]["prefix"].items():
                snap = [s for u, s, _ in run.snapshots if u < upto]
                pred_band = score.band(snap[-1].members, by_id, upto) if snap else [0] * upto
                row[cond]["band"][f"{frac:.2f}"] = score.band_scores(
                    pred_band, score.prefix_gold(pair, upto)
                )
            row[cond]["edges"] = _edges(mid, run.final.edges, judged["edge"])
            row[cond]["pairs"] = _pairs(mid, run.final.edges, items, judged["pair"])
            row[cond]["remention"] = score.remention(g, agreed, by_id, _first_judged(run.snapshots))
            row[cond]["delay"] = score.first_display_delay(
                run.snapshots, g, agreed, by_id, run.batch_index, BATCH_SECONDS
            )
            row[cond]["seconds"] = sorted(run.seconds)
            row[cond]["cost"] = {
                "calls": run.calls,
                "tokens_in": run.tokens_in,
                "tokens_out": run.tokens_out,
                "shared_prefix": run.shared_prefix,
                "system_tokens": run.system_tokens,
                "parse_failures": run.parse_failures,
                "dead_rounds": run.dead_rounds,
                "rounds": len(run.snapshots),
                "field_failures": run.field_failures,
            }
        for fin in ("F0", "F1", "F2"):
            row[fin]["cost"] = {"tokens_in": p[fin].tokens_in, "tokens_out": p[fin].tokens_out}
        for cond in ("F0", "F1", "F2"):
            row[cond]["remention"] = score.remention(
                g, agreed, by_id, lambda _x, m=p[cond].members: m
            )
        for cond in ("F0", "F1", "F2"):
            row[cond]["titles"] = _titles(mid, p[cond].agendas, judged["title"])
        d = p["drift"]
        for cond, run_d, alerts in (
            ("D0", d, d.alerts_d0),
            ("D1", d, d.alerts_d1),
            ("D1-gateless", p["drift_gateless"], p["drift_gateless"].alerts_d1),
        ):
            caught, dup, loose, waits = score.alert_items(
                alerts, run_d.spans, spans, refs[0].labels if refs and refs[0] else []
            )
            grades = [judged["alert"].get(f"{mid}|{a.start}", {}) for a in alerts]
            right = sum(1 for j in grades if _both(j, "DRIFT"))
            wrong = sum(1 for j in grades if _either(j, "NOT"))
            row[cond] = {
                "alerts": len(alerts),
                "inside": caught,
                "waits": waits,
                "duplicates": dup,
                "loose": loose,
                "unjudged": len(alerts) - right - wrong,
                "spans": len(spans),
                "right": right,
                "wrong": wrong,
                "unconfirmed": run_d.unconfirmed if cond != "D0" else 0,
                "calls": run_d.calls,
                "failures": run_d.failures,
                "tokens_in": run_d.tokens_in,
                "tokens_out": run_d.tokens_out,
                "system_tokens": run_d.system_tokens,
                "skipped": run_d.skipped,
                "forced_cuts": windows.forced_cuts(lines),
            }
        rows.append(row)
    return rows


def _first_judged(snapshots: Sequence[tuple[int, Any, float]]) -> Any:
    """요약을 처음 어느 안건에든 붙인 바퀴의 소속을 돌려줍니다. 끝까지 안 붙으면 최종 소속입니다(실시간 판단 그대로)."""

    def at(x: str) -> dict[str, int]:
        for _, st, _ in snapshots:
            if x in st.members:
                return st.members
        return snapshots[-1][1].members if snapshots else {}

    return at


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
        13: 2.18,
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
    for cond in ("F0", "F1", "F2", "L1", "L2", "L1-full", "C2"):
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
    for cond in ("L1", "L2", "L1-full"):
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
        "| 재언급 | 다시 꺼낸 수 | 앞 띠에 이음 | 다른 안건 | 안 붙음 |",
        "|---|---|---|---|---|",
    ]
    for cond in ("L1", "L2", "L1-full", "F0", "F1", "F2"):
        t = {
            k: sum(r[cond]["remention"][k] for r in rs)
            for k in ("returns", "joined", "split", "missed")
        }
        lines.append(f"| {cond} | {t['returns']} | {t['joined']} | {t['split']} | {t['missed']} |")
    lines += [
        "",
        "| 이탈 | 주입 재현 | 알림까지 묶음(중앙) | 알림 정밀 | 회의당 틀린 알림 | 중복 | 확인 기회 없음 |",
        "|---|---|---|---|---|---|---|",
    ]
    for cond in ("D0", "D1", "D1-gateless"):
        d = [r[cond] for r in rs]
        lines.append(
            f"| {cond} | {sum(x['inside'] for x in d)}/{sum(x['spans'] for x in d)} "
            f"| {statistics.median(w) if (w := [v for x in d for v in x['waits']]) else '-'} | {sum(x['right'] for x in d)}/{sum(x['right'] + x['wrong'] for x in d)} "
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


def _tri(values: Sequence[float], low: float | None = None, high: float | None = None) -> str:
    """회의별 값의 95% t 구간으로 문턱을 가릅니다. 구간이 문턱 안이면 통과, 밖이면 실패, 걸치면 미결."""
    xs = [v for v in values if not math.isnan(v)]
    if len(xs) < 2:
        return "미결"
    lo, hi = _t_interval(xs)
    ok = (low is None or lo >= low) and (high is None or hi <= high)
    bad = (low is not None and hi < low) or (high is not None and lo > high)
    return "통과" if ok else ("실패" if bad else "미결")


def _wilson(hit: int, n: int) -> str:
    """사건 비율과 95% 윌슨 구간입니다. 판정이 아니라 보고값입니다."""
    if not n:
        return "보고 0/0"
    z, p = 1.96, hit / n
    mid = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return f"보고 {hit}/{n} [{mid - half:.0%}, {mid + half:.0%}]"


def _ratio_of(a: float, b: float) -> float:
    return a / b if b else math.nan


def _verdicts(rs: Sequence[dict[str, Any]], agree: float) -> list[str]:
    out = [
        "판정은 회의별 값의 95% t 구간으로 — 구간이 문턱 안이면 통과, 밖이면 실패, 걸치면 미결. 하나라도 실패면 기각, 실패 없이 미결이 있으면 미결.",
        "",
        "| 구성요소 | 판정 | 조건별 |",
        "|---|---|---|",
    ]

    def acc(cond: str) -> list[float]:
        return [a if (a := _acc(r, cond)) is not None else math.nan for r in rs]

    def line(name: str, checks: dict[str, str]) -> None:
        verdict = (
            "기각"
            if "실패" in checks.values()
            else ("미결" if "미결" in checks.values() else "채택 후보")
        )
        out.append(
            f"| {name} | {verdict} | " + " · ".join(f"{k} {v}" for k, v in checks.items()) + " |"
        )

    agree_m = [_ratio_of(r["agreed"], r["items"]) for r in rs]
    for cond in ("F0", "F1", "F2"):
        checks = {
            "소속 ≥80%": _tri(acc(cond), low=MEMBERSHIP_ABS),
            "합의율 ≥70%": _tri(agree_m, low=AGREEMENT_MIN),
            "안건 수 비 0.7~1.5": _tri(
                [r[cond]["agenda_ratio"] or math.nan for r in rs], low=0.7, high=1.5
            ),
            "안건 밖 재현 ≥80%": _tri(
                [_ratio_of(r[cond]["outside_hit"], r[cond]["outside_gold"]) for r in rs], low=0.8
            ),
        }
        if cond != "F0":
            checks["F0 대비 > −3%p"] = _tri(
                [a - b for a, b in zip(acc(cond), acc("F0"), strict=True)], low=NONINFERIOR
            )
        line(f"회의 뒤 {cond}", checks)
    for cond in ("L1", "L2", "L1-full"):
        bands = [r[cond]["band"].get("0.67", {}) for r in rs]
        e = [r[cond]["edges"] for r in rs]
        pr = [r[cond]["pairs"] for r in rs]
        secs = sorted(x for r in rs for x in r[cond]["seconds"])
        delay = [d for r in rs for d in r[cond]["delay"]]
        p95 = secs[int(0.95 * (len(secs) - 1))] if secs else math.nan
        checks = {
            "띠 재현 ≥70%": _tri(
                [_ratio_of(b.get("recall_hit", 0), b.get("should", 0)) for b in bands], low=BAND_MIN
            ),
            "띠 정밀 ≥70%": _tri(
                [_ratio_of(b.get("precision_hit", 0), b.get("shown", 0)) for b in bands],
                low=BAND_MIN,
            ),
            "간선 틀림 <10%": _tri(
                [_ratio_of(x["wrong"], x["judged"]) for x in e], high=EDGE_WRONG
            ),
            "간선 잡음 ≤20%": _tri(
                [_ratio_of(x["noise"], x["judged"]) for x in e], high=EDGE_NOISE
            ),
            "필수 누락 ≤30%": _tri(
                [_ratio_of(x["missed"], x["positive"]) for x in pr], high=PAIR_MISS
            ),
            f"첫 띠 중앙 ≤{DELAY_BATCHES * 15}초": "미결"
            if not delay
            else ("통과" if statistics.median(delay) <= DELAY_BATCHES * 15 else "실패"),
            f"호출 p95 ≤{CALL_SECONDS}초": "미결"
            if math.isnan(p95)
            else ("통과" if p95 <= CALL_SECONDS else "실패"),
        }
        checks["(보고) 호출 실패·동시 결손 바퀴"] = (
            f"보고 {sum(r[cond]['cost']['parse_failures'] for r in rs)}/{sum(r[cond]['cost']['calls'] for r in rs)}"
            f" · {sum(r[cond]['cost']['dead_rounds'] for r in rs)}/{sum(r[cond]['cost']['rounds'] for r in rs)}"
        )
        if cond == "L1":
            checks["L2 대비 소속 > −3%p"] = _tri(
                [a - b for a, b in zip(acc("L1"), acc("L2"), strict=True)], low=NONINFERIOR
            )
        line(f"회의 중 {cond}", checks)
    for cond in ("D0", "D1"):
        d = [r[cond] for r in rs]
        checks = {
            "회의 목적 입력": "미결(데이터에 목적 없음 — 첫머리 10줄로 대신)",
            "주입 재현 ≥80%": _tri([_ratio_of(x["inside"], x["spans"]) for x in d], low=INJ_RECALL),
            "알림 정밀 ≥85%": "미결(판정 빠짐·불합의·불확실 알림 있음)"
            if any(x["unjudged"] for x in d)
            else _tri(
                [_ratio_of(x["right"], x["right"] + x["wrong"]) for x in d], low=ALERT_PRECISION
            ),
            "(진단) 문 끈 주입 재현": _wilson(
                sum(r["D1-gateless"]["inside"] for r in rs), sum(x["spans"] for x in d)
            ),
            "주입 재현 윌슨": _wilson(sum(x["inside"] for x in d), sum(x["spans"] for x in d)),
            "회의당 틀린 알림 ≤0.5": _tri([float(x["wrong"]) for x in d], high=FALSE_ALERTS),
            "반복 알림 0": "통과" if sum(x["duplicates"] for x in d) == 0 else "실패",
        }
        line(f"이탈 {cond}", checks)
    f0 = sum(r["F0"]["cost"]["tokens_in"] + r["F0"]["cost"].get("tokens_out", 0) for r in rs)
    cached = sum(r["L1"]["cost"]["system_tokens"] + r["D1"].get("system_tokens", 0) for r in rs)
    for fin in ("F0", "F1", "F2"):
        total = sum(
            r["L1"]["cost"]["tokens_in"]
            + r["L1"]["cost"]["tokens_out"]
            + r["D1"].get("tokens_in", 0)
            + r["D1"].get("tokens_out", 0)
            + r[fin]["cost"]["tokens_in"]
            + r[fin]["cost"].get("tokens_out", 0)
            for r in rs
        )
        units, units_cached = total / max(1, f0), (total - cached) / max(1, f0)
        line(
            f"파이프라인 L1 + D1 + {fin}",
            {
                f"비용 원시 ≤{COST_UNITS}단위 ({units:.2f})": "통과"
                if units <= COST_UNITS
                else "실패",
                f"(참고) 고정부 캐시 가정 {units_cached:.2f}단위": "보고",
                "분류 cycle 비차단": "미결(구조상 cycle 밖, 실험에서 못 잼)",
                "전체 비용": "미결(추출·정밀 분류 경로를 이 실험이 돌리지 않음 — 위 값은 새 노드의 추가분)",
            },
        )
    return out


def _word(ok: bool) -> str:
    return "채택 후보" if ok else "기각"
