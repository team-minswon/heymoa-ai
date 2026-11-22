"""자리별 최적 설정: 회의·케이스 단위 튜닝/보류 반분, 튜닝에서 고르고 보류에서 확인합니다.

축: 질문 형식(variant·점수 키) × 모델 하나 / 상위 앙상블(확률 평균) × 문턱. 목표 = LLM 두 계열 합의 κ, 조건별 순위 ρ.
usage: optimize.py <seat>
"""
import json, sys, hashlib, itertools, collections, statistics as st
import dec_metrics as D
from common import MODELS, kappa, p50

seat = sys.argv[1]
VARIANTS = {"faith": [("v1", "s_choice"), ("v1", "s_noul"), ("v2", "s_choice"), ("v2", "s_noul")] + [("v3", "s_choice"), ("v3", "s_noul"), ("b8", "s_choice"), ("b8", "s_noul")],
            "claims": [("v1", "s_choice"), ("v1", "s_noul"), ("v2", "s_choice"), ("v2", "s_noul"), ("v3", "s_choice"), ("v3", "s_noul")],
            "links": [("v1", "s_noul"), ("v1", "s_combo"), ("v2", "s_noul"), ("v2", "s_combo"), ("v3", "s_noul"), ("v3", "s_combo")],
            "cover": [("v1", "s_cov"), ("v2", "s_cov"), ("b4", "s_cov")]}[seat]
# LLM 한 건 판정 비용(USD, 두 계열 합). 실측 또는 토큰 추정 — 아래 llm_cost() 가 채웁니다.


def targets():
    if seat == "faith":
        it = D.J("faith-items.json")
        return it, {x["id"]: x["sol"] in D.WRONG for x in it}, {x["id"]: x["sonnet"] in D.WRONG for x in it}, lambda x: x["case"]
    if seat == "claims":
        it = [x for x in D.J("claims-items.json") if x["lane"] == "chat"] if len(sys.argv) < 3 else [x for x in D.J("claims-items.json") if x["lane"] == sys.argv[2]]
        son = {}
        for r in D.jl("llm-claims.jsonl"):
            a = r["answer"]
            if a and a.get("status") == "판정함" and a.get("label") in D.CLAIM_CRIT: son[r["id"]] = a["label"] in D.BAD
        return it, {x["id"]: x["bad"] for x in it}, son, lambda x: x["case"]
    if seat == "links":
        it = D.J("links-items.json")["items"]; fate = {x["id"]: x["fate"] for x in it}; V = collections.defaultdict(dict)
        for r in D.jl("llm-links.jsonl"):
            for i, g in r["answer"].items():
                if g: V[r["who"]][i] = g["same_work"] == "아니오" or g["correct"] != fate[i] or g["grade"] == "틀림"
        return it, V["sonnet"], V["sol"], lambda x: x["row"]["meeting"]
    it = D.J("cover-items.json"); sec = {}
    for r in D.jl("llm-cover.jsonl"): sec.update({i: v == "covered" for i, v in r["answer"].items() if v})
    # 회의가 2개뿐이라 (회의, 조건) 묶음으로 나눕니다
    return it, {x["id"]: x["llm"] == "covered" for x in it}, sec, lambda x: x["case"]


SPLIT = {}


def make_split(items, grp):
    """회의·케이스 묶음을 해시 순으로 늘어놓고 항목 수가 적은 쪽에 넣어 반분합니다."""
    size = collections.Counter(grp(x) for x in items); n = [0, 0]
    for g in sorted(size, key=lambda g: hashlib.sha1(g.encode()).hexdigest()):
        h = 0 if n[0] <= n[1] else 1; SPLIT[g] = h; n[h] += size[g]


def half(g):
    return SPLIT[g]  # 0 튜닝 · 1 보류


def wkappa(p, y, w):
    """가중(모집단 환산) κ."""
    W = sum(w); po = sum(wi for a, b, wi in zip(p, y, w) if a == b) / W
    pa = sum(wi for a, wi in zip(p, w) if a) / W; pb = sum(wi for b, wi in zip(y, w) if b) / W
    pe = pa * pb + (1 - pa) * (1 - pb)
    return (po - pe) / (1 - pe) if pe < 1 else float("nan")


def llm_cost(items, ids):
    """LLM 두 계열 한 건 판정 비용(USD). 실측(OpenRouter usage.cost)이 있으면 그것, 없으면 토큰 추정."""
    if seat == "claims":
        son = [r.get("cost", 0) for r in D.jl("llm-claims.jsonl") if r.get("cost") and r["id"] in set(ids)]
        return 6.86813976 / 10478 + (st.mean(son) if son else 0.007)  # flash 실측(e008 원장) + sonnet 실측
    if seat == "links":
        rs = D.jl("llm-links.jsonl"); per = collections.defaultdict(list)
        for r in rs:
            if r.get("cost"): per[r["who"]].append(r["cost"] / max(1, len(r["answer"])))
        return sum(st.mean(v) for v in per.values()) if per else float("nan")
    if seat == "cover":
        rs = [r for r in D.jl("llm-cover.jsonl") if r.get("cost")]
        return 2 * st.mean(r["cost"] / len(r["answer"]) for r in rs) if rs else float("nan")
    # faith: 묶음 25건 호출. 입력 = 지시문/25 + 명제·근거, 글자/1.5 토큰 · 출력 ~40토큰(+sol 추론 ~60)
    byid = {x["id"]: x for x in items}
    tok = st.mean((len(D.FAITH_MD) / 25 + len(byid[i]["item"]) + len(byid[i]["evidence"])) / 1.5 for i in ids)
    return tok * (4.0 + 2.2) / 1e6 + 100 * 20 / 1e6 + 40 * 11 / 1e6


def rho(a, b):
    try: return st.correlation(a, b, method="ranked")
    except Exception: return float("nan")


def best_thr(s, y):
    best = (-2, 0.5)
    for t in sorted(set(round(v, 3) for v in s)):
        k = kappa([v >= t for v in s], y)
        if k == k and k > best[0]: best = (k, t)
    return best


def main():
    items, A, B, grp = targets()
    ids = [x["id"] for x in items if x["id"] in A and x["id"] in B]
    byid = {x["id"]: x for x in items}
    make_split([byid[i] for i in ids], grp)
    LLM = llm_cost(items, ids)
    Y = {i: A[i] and B[i] for i in ids}
    T = [i for i in ids if half(grp(byid[i])) == 0]; H = [i for i in ids if half(grp(byid[i])) == 1]
    conds = sorted({byid[i]["cond"] for i in ids})

    def rates(sel, flag):
        out = []
        for c in conds:
            xs = [byid[i] for i in sel if byid[i]["cond"] == c]; tw = sum(x.get("w", 1) for x in xs)
            out.append(sum(x.get("w", 1) * float(flag(x["id"])) for x in xs) / tw if tw else float("nan"))
        return out
    print(f"# {seat}  표본 {len(ids)} (튜닝 {len(T)} · 보류 {len(H)})  합의 양성 {sum(Y.values())}")
    print(f"  LLM 기준선 κ(A,B) 튜닝 {kappa([A[i] for i in T], [B[i] for i in T]):.3f} · 보류 {kappa([A[i] for i in H], [B[i] for i in H]):.3f}"
          f" · κ(A,합의) 보류 {kappa([A[i] for i in H], [Y[i] for i in H]):.3f} · κ(B,합의) 보류 {kappa([B[i] for i in H], [Y[i] for i in H]):.3f}"
          f" · 보류 가중 κ(A,B) {wkappa([A[i] for i in H], [B[i] for i in H], [byid[i].get('w', 1) for i in H]):.3f}"
          f" · 보류 조건별 비율 |A-합의| {st.mean(abs(a - b) for a, b in zip(rates(H, lambda i: A[i]), rates(H, lambda i: Y[i]))):.3f}"
          f" · 보류 순위 ρ(A율,B율) {rho(rates(H, lambda i: A[i]), rates(H, lambda i: B[i])):.2f}")
    # 구성 점수표
    S, cost, lat = {}, {}, {}
    for var, key in VARIANTS:
        try: res, calls = D.results(seat, var)
        except Exception: continue
        for m in MODELS:
            R = res.get(m) or {}
            sc = {i: R[i][key] for i in ids if R.get(i) and R[i].get(key) is not None}
            if len(sc) < 0.9 * len(ids): continue
            S[(var, key, m)] = sc
            cs = calls[m]; cost[(var, m)] = sum(r.get("cost", 0) for r in cs) / max(len(R), 1)
            lat[(var, m)] = p50([r["s"] for r in cs if "s" in r])
    rows = []

    def evaluate(name, cfgs):
        sc = {i: st.mean(S[c][i] for c in cfgs) for i in ids if all(i in S[c] for c in cfgs)}
        t = [i for i in T if i in sc]; h = [i for i in H if i in sc]
        kt, thr = best_thr([sc[i] for i in t], [Y[i] for i in t])
        kh = kappa([sc[i] >= thr for i in h], [Y[i] for i in h])
        r = rho(rates(h, lambda i: sc[i] >= thr), rates(h, lambda i: Y[i]))
        rs = rho(rates(h, lambda i: sc[i]), rates(h, lambda i: Y[i]))  # 확률 평균으로 잰 조건별 비율
        mae = st.mean(abs(a - b) for a, b in zip(rates(h, lambda i: sc[i] >= thr), rates(h, lambda i: Y[i])))
        c = sum(cost[(v, m)] for v, _, m in cfgs) * 1000
        # 변형이 같으면 한 호출로 두 점수를 얻습니다(같은 호출 비용을 두 번 세지 않음)
        c = sum(cost[k] for k in {(v, m) for v, _, m in cfgs}) * 1000
        l = max(lat[(v, m)] for v, _, m in cfgs)
        rows.append({"name": name, "cfgs": cfgs, "kt": kt, "kh": kh, "thr": thr, "rho": r, "rho_soft": rs, "mae": mae, "cost": c, "p50": l, "sc": sc})
    for c in S: evaluate(f"{c[2]} {c[0]}/{c[1]}", [c])
    top = sorted([r for r in rows], key=lambda r: -r["kt"])[:6]
    for n in (2, 3):
        for combo in itertools.combinations([r["cfgs"][0] for r in top], n):
            if len({m for _, _, m in combo}) < n: continue
            evaluate("앙상블 " + "+".join(f"{m.split('/')[-1]}({v}/{k[2:]})" for v, k, m in combo), list(combo))
    rows.sort(key=lambda r: -r["kt"])
    print("\n  상위 구성(튜닝 κ 순) — 보류 κ · 보류 순위 ρ · 문턱 · $/천건 · p50")
    for r in rows[:15]:
        print(f"    {r['name'][:80]:80} 튜닝 {r['kt']:.3f} 보류 {r['kh']:.3f} ρ {r['rho']:.2f} 문턱 {r['thr']:.2f} ${r['cost']:.3f} {r['p50']:.2f}s")
    print("\n  모델별 최고 단일(튜닝 κ 기준 형식 선택)")
    for m in MODELS:
        mr = [r for r in rows if len(r["cfgs"]) == 1 and r["cfgs"][0][2] == m]
        if mr:
            r = max(mr, key=lambda r: r["kt"])
            print(f"    {m:32} {r['cfgs'][0][0]}/{r['cfgs'][0][1]:8} 튜닝 {r['kt']:.3f} 보류 {r['kh']:.3f} ρ {r['rho']:.2f} 문턱 {r['thr']:.2f} ${r['cost']:.3f} {r['p50']:.2f}s")
    # 파레토(튜닝 κ 와 비용) — 보류 값 함께
    print("\n  파레토(튜닝 κ↑·비용↓)")
    par = []
    for r in sorted(rows, key=lambda r: (r["cost"], -r["kt"])):
        if not par or r["kt"] > par[-1]["kt"] + 1e-9: par.append(r)
    for r in par:
        print(f"    ${r['cost']:.3f}/천건 {r['p50']:.2f}s  튜닝 {r['kt']:.3f} 보류 {r['kh']:.3f} ρ {r['rho']:.2f}/soft {r['rho_soft']:.2f}  {r['name'][:80]}")
    # 선택: 튜닝 κ 최고에서 0.01 안이면 싼 쪽
    kbest = rows[0]["kt"]
    pick = min([r for r in rows if r["kt"] >= kbest - 0.01], key=lambda r: (r["cost"], r["p50"]))
    hh = [i for i in H if i in pick["sc"]]
    pick["kh_w"] = wkappa([pick["sc"][i] >= pick["thr"] for i in hh], [Y[i] for i in hh], [byid[i].get("w", 1) for i in hh])
    pick["llm_cost"] = LLM * 1000
    print(f"\n  LLM 두 계열 판정 비용 ≈ ${LLM * 1000:.2f}/천건")
    print(f"  선택: {pick['name']} 문턱 {pick['thr']:.2f} · 보류 κ {pick['kh']:.3f}(튜닝 {pick['kt']:.3f}) · 보류 모집단 가중 κ {pick['kh_w']:.3f} · 보류 ρ {pick['rho']:.2f}(확률평균 {pick['rho_soft']:.2f}) · 조건별 비율 평균 절대 오차 {pick['mae']:.3f} · ${pick['cost']:.3f}/천건 · p50 {pick['p50']:.2f}s")
    # 2단: 문턱에서 가까운 것부터 LLM(두 계열 합의)에 넘김. 넘긴 건은 합의와 같게 맞음
    sc, thr = pick["sc"], pick["thr"]
    h = [i for i in H if i in sc]
    order = sorted(h, key=lambda i: abs(sc[i] - thr))
    print("  2단(보류 셋): 모집단 기준 넘김 비율 → 표본 κ · 순위 ρ · 가중 κ · 비용")
    for f in (0, .1, .2, .3, .5):
        tw = sum(byid[i].get("w", 1) for i in h); acc_w = 0; sent = set()
        for i in order:  # 넘김 비율은 모집단(가중) 기준
            if acc_w + byid[i].get("w", 1) > f * tw + 1e-9: break
            sent.add(i); acc_w += byid[i].get("w", 1)
        pred = {i: (Y[i] if i in sent else sc[i] >= thr) for i in h}
        print(f"    {int(f * 100):3}% κ {kappa([pred[i] for i in h], [Y[i] for i in h]):.3f} ρ {rho(rates(h, lambda i: pred[i]), rates(h, lambda i: Y[i])):.2f}"
              f"  가중 κ {wkappa([pred[i] for i in h], [Y[i] for i in h], [byid[i].get('w', 1) for i in h]):.3f}"
              f"  ${pick['cost'] + f * LLM * 1000:.2f}/천건 (LLM 대비 {(pick['cost'] + f * LLM * 1000) / (LLM * 1000):.1%})")
    json.dump({k: v for k, v in pick.items() if k != "sc"}, open(D.CAP / f"pick-{seat}{'-' + sys.argv[2] if len(sys.argv) > 2 else ''}.json", "w"), ensure_ascii=False, default=str)


main()
