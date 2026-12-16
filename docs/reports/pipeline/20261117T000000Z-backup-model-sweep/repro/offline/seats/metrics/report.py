"""자리별 표: LLM 두 계열 기준선, 결정 모델별 일치·κ·AUC·최적 문턱·지연·천 건당 비용·실패율, 조건별 지표 순위 보존(스피어만).

usage: report.py <seat> <variant> [score-key]
"""
import json, sys, collections, statistics as st
import dec_metrics as D
from common import MODELS, kappa, agree, auc, best_threshold, p50

seat, variant = sys.argv[1:3]
KEY = sys.argv[3] if len(sys.argv) > 3 else None


def rho(a, b):
    try: return st.correlation(a, b, method="ranked")
    except Exception: return float("nan")


def wrate(xs, flag):
    """층화 가중 비율."""
    tw = sum(x["w"] for x in xs)
    return sum(x["w"] for x in xs if flag(x)) / tw if tw else float("nan")


def binary_seat(items, A, B, names, score_keys):
    """A·B: id → bool(양성=틀림/근거 없음). 합의 = 둘 다 양성."""
    ids = [x["id"] for x in items if A.get(x["id"]) is not None and B.get(x["id"]) is not None]
    a = [A[i] for i in ids]; b = [B[i] for i in ids]; both = [p and q for p, q in zip(a, b)]
    byid = {x["id"]: x for x in items}
    print(f"## {seat} {variant}  표본 {len(ids)}  양성 {names[0]} {sum(a)} · {names[1]} {sum(b)} · 둘 다 {sum(both)}")
    print(f"  LLM 기준선 {names[0]}↔{names[1]} 일치 {agree(a, b):.3f} κ {kappa(a, b):.3f}")
    conds = sorted({byid[i]["cond"] for i in ids})
    rate = lambda f: [wrate([byid[i] for i in ids if byid[i]["cond"] == c], f) for c in conds]
    llm_both = rate(lambda x: A[x["id"]] and B[x["id"]])
    print(f"  조건 {len(conds)}개 합의 비율 " + " ".join(f"{c}:{r:.3f}" for c, r in zip(conds, llm_both)))
    print(f"  지표 순위 LLM끼리 ρ({names[0]}율,{names[1]}율)={rho(rate(lambda x: A[x['id']]), rate(lambda x: B[x['id']])):.2f}")
    res, calls = D.results(seat, variant)
    for sk in score_keys:
        print(f"  [점수 {sk}]")
        for m in MODELS:
            R = res.get(m)
            if not R: continue
            ok = [i for i in ids if R.get(i) and R[i].get(sk) is not None]
            if len(ok) < 20: print(f"    {m:32} 답 {len(ok)}"); continue
            s = [R[i][sk] for i in ok]; tb = [A[i] and B[i] for i in ok]
            acc, thr, kp = best_threshold(s, tb)
            pred = {i: R[i][sk] >= thr for i in ok}
            dec_rate = [wrate([byid[i] for i in ok if byid[i]["cond"] == c], lambda x: pred[x["id"]]) for c in conds]
            llm_rate = [wrate([byid[i] for i in ok if byid[i]["cond"] == c], lambda x: A[x["id"]] and B[x["id"]]) for c in conds]
            cs = calls[m]; nerr = sum("err" in r for r in cs)
            cost = sum(r.get("cost", 0) for r in cs) / max(len(R), 1) * 1000
            print(f"    {m:32} n={len(ok):3} AUC 합의 {auc(s, tb):.3f} · {names[0]} {auc(s, [A[i] for i in ok]):.3f} · {names[1]} {auc(s, [B[i] for i in ok]):.3f}"
                  f" | 문턱 {thr:.2f} 일치 {acc:.3f} κ {kp:.3f} (κ {names[0]} {kappa([pred[i] for i in ok], [A[i] for i in ok]):.3f} · {names[1]} {kappa([pred[i] for i in ok], [B[i] for i in ok]):.3f})"
                  f" | 순위 ρ {rho(dec_rate, llm_rate):.2f} | p50 {p50([r['s'] for r in cs if 's' in r]):.2f}s · ${cost:.3f}/천건 · 실패 {nerr / len(cs):.1%}")


def main():
    if seat == "faith":
        items = D.J("faith-items.json")
        binary_seat(items, {x["id"]: x["sol"] in D.WRONG for x in items}, {x["id"]: x["sonnet"] in D.WRONG for x in items},
                    ("sol", "sonnet"), [KEY] if KEY else ["s_choice", "s_noul"])
    elif seat == "claims":
        items = D.J("claims-items.json"); son = {}
        for r in D.jl("llm-claims.jsonl"):
            a = r["answer"]
            if a and a.get("status") == "판정함" and a.get("label") in D.CLAIM_CRIT: son[r["id"]] = a["label"] in D.BAD
        for lane in ("chat", "summary"):
            L = [x for x in items if x["lane"] == lane]
            print(f"\n### lane {lane}")
            binary_seat(L, {x["id"]: x["bad"] for x in L}, son, ("flash", "sonnet"), [KEY] if KEY else ["s_choice", "s_noul"])
    elif seat == "links":
        d = D.J("links-items.json"); items = d["items"]; fate = {x["id"]: x["fate"] for x in items}
        V = collections.defaultdict(dict)
        for r in D.jl("llm-links.jsonl"):
            for i, g in r["answer"].items():
                if g: V[r["who"]][i] = g["same_work"] == "아니오" or g["correct"] != fate[i] or g["grade"] == "틀림"
        print("옛 판정(links.jsonl 저장 등급)↔Sonnet v3 κ",
              f"{kappa([x['old']['grade'] == '틀림' for x in items if x['id'] in V['sonnet']], [V['sonnet'][x['id']] for x in items if x['id'] in V['sonnet']]):.3f}")
        binary_seat(items, V["sonnet"], V["sol"], ("sonnet", "sol"), [KEY] if KEY else ["s_noul", "s_combo"])
    elif seat == "cover":
        cover_report()


def cover_report():
    items = D.J("cover-items.json"); byid = {x["id"]: x for x in items}
    sec = {}
    for r in D.jl("llm-cover.jsonl"): sec.update({i: v for i, v in r["answer"].items() if v})
    orig = {x["id"]: x["llm"] for x in items}
    ids = [i for i in orig if i in sec]
    a = [orig[i] for i in ids]; b = [sec[i] for i in ids]
    print(f"## cover {variant}  표본 {len(items)} (둘째 계열 있음 {len(ids)})  원판정 {dict(collections.Counter(orig.values()))}")
    print(f"  LLM 기준선 원판정↔둘째 계열 3분류 일치 {agree(a, b):.3f} κ {kappa(a, b):.3f} · 담김(covered) 이분 κ {kappa([x == 'covered' for x in a], [x == 'covered' for x in b]):.3f}"
          f" · 빠짐(absent) 이분 κ {kappa([x == 'absent' for x in a], [x == 'absent' for x in b]):.3f}")
    conds = sorted({x["cond"] for x in items})
    agreed = lambda c: [x["id"] for x in items if x["cond"] == c and x["agreed"]]

    def rates(lab, f):
        return [sum(f(lab[i]) for i in agreed(c) if i in lab) / max(1, sum(1 for i in agreed(c) if i in lab)) for c in conds]
    r_orig = rates(orig, lambda v: v == "covered"); r_sec = rates(sec, lambda v: v == "covered")
    print(f"  조건별 담김률(agreed) 원판정 " + " ".join(f"{c}:{r:.2f}" for c, r in zip(conds, r_orig)))
    print(f"  지표 순위 LLM끼리 ρ(담김률)={rho(r_orig, r_sec):.2f} · ρ(담김+일부)={rho(rates(orig, lambda v: v != 'absent'), rates(sec, lambda v: v != 'absent')):.2f}")
    res, calls = D.results("cover", variant)
    for m in MODELS:
        R = res.get(m)
        if not R: continue
        ok = [x["id"] for x in items if R.get(x["id"])]
        if len(ok) < 20: print(f"    {m:32} 답 {len(ok)}"); continue
        lab = {i: R[i]["label"] for i in ok}
        s_cov = [R[i]["s_cov"] for i in ok]
        acc, thr, kp = best_threshold(s_cov, [orig[i] == "covered" for i in ok])
        pc = {i: ("covered" if R[i]["s_cov"] >= thr else "x") for i in ok}
        both = [i for i in ok if i in sec]
        cs = calls[m]; nerr = sum("err" in r for r in cs)
        cost = sum(r.get("cost", 0) for r in cs) / max(len(R), 1) * 1000
        print(f"    {m:32} n={len(ok):3} 3분류 κ 원 {kappa([lab[i] for i in ok], [orig[i] for i in ok]):.3f} · 둘째 {kappa([lab[i] for i in both], [sec[i] for i in both]):.3f}"
              f" | 담김 AUC 원 {auc(s_cov, [orig[i] == 'covered' for i in ok]):.3f} · 둘째 {auc([R[i]['s_cov'] for i in both], [sec[i] == 'covered' for i in both]):.3f}"
              f" · 빠짐 AUC {auc([-R[i]['s_any'] for i in ok], [orig[i] == 'absent' for i in ok]):.3f}"
              f" | 문턱 {thr:.2f} 담김 일치 {acc:.3f} κ {kp:.3f} | 순위 ρ 담김 {rho(rates(pc, lambda v: v == 'covered'), r_orig):.2f}"
              f" · argmax {rho(rates(lab, lambda v: v == 'covered'), r_orig):.2f} | 담김률 argmax 평균 {st.mean(rates(lab, lambda v: v == 'covered')):.2f} vs LLM {st.mean(r_orig):.2f}"
              f" | p50 {p50([r['s'] for r in cs if 's' in r]):.2f}s · ${cost:.3f}/천단위 · 실패 {nerr / len(cs):.1%}")


main()
