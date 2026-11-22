"""자리마다 최적 설정을 튜닝 셋에서 고르고 보류 셋에서 확인합니다.

  optimize.py <seat>...     seat: verify pairs candidate agenda recon items
나누기: 회의(또는 묶음) 단위 해시로 반반. 고르는 축: 질문 형식 × 모델 하나, 상위 단일 설정 2~3개 앙상블(확률 평균), 문턱(튜닝 셋 κ 최대).
선택: 튜닝 κ 최대, 0.02 안쪽이면 비용이 낮은 쪽. 보고: 보류 κ(튜닝 κ), 천 건당 비용, p50(앙상블은 단위마다 가장 느린 호출).
"""
import hashlib, itertools, json, statistics as st, sys
from pathlib import Path

import dec, generic

HERE = dec.HERE
VARIANTS = {"verify": ["link", "cond", "choice", "full"], "pairs": ["link", "cond", "full"], "candidate": ["choice", "noul", "full"],
            "agenda": ["chain", "strict", "full", "strict@4", "strict@8", "strict@16"], "recon": ["same", "chain", "full", "same@4", "same@8", "same@16"], "items": ["v1", "v2", "full"]}
TARGET = {"verify": "sol", "pairs": "sol", "candidate": "sol", "agenda": "gold", "recon": "gold", "items": "sol"}
CHOICE = {"candidate", "items"}


SPLITS = 20


def half(g, seed=0): return int(hashlib.sha256(f"{seed}|{g}".encode()).hexdigest(), 16) % 2  # 0 튜닝 · 1 보류


def seat_units(seat):
    """(단위들, 결과 경로 함수, 점수/확률 함수). 단위: key, group, refs."""
    if seat in ("verify", "pairs", "candidate"):
        import rel_seats as R
        us = R.units(seat); out = []
        for u in us:
            if seat == "candidate":
                refs = {"sol": u.get("sol"), "luna": u.get("luna")}
            else:
                sol = (u["sol"] is not None) if "sol_ans" in u else None
                refs = {"sol": sol, "luna": (u["luna"] is not None) if "luna_ans" in u else None,
                        "sol∧sonnet": sol if "son" in u and sol is not None and (u["son"] is not None) == sol else None}
            out.append({**u, "group": u["call"], "refs": refs})
        path = lambda v, m: R.OUT / f"rel-{seat}-{v}-{m.replace('/', '_')}.jsonl"
        if seat == "candidate":
            def fn(u, r, v):
                a = r["answers"]
                if v == "noul":
                    pr = {c: a[c]["noul"] for c in u["cands"]}; top = max(pr.values()); return pr | {"없음": 1 - top}
                return a["pick"]["probabilities"]
        else:
            fn = lambda u, r, v: R.pred_hpair(u, r, v)
        return out, path, fn
    mod = __import__({"agenda": "agenda_seat", "recon": "recon_seat", "items": "items_seat"}[seat])
    us = mod.units()
    for u in us:
        u["group"] = {"agenda": lambda u: u["bkey"].split("#")[0], "recon": lambda u: u["key"].split("|")[0].rsplit("#", 1)[0],
                      "items": lambda u: u["call"]}[seat](u)
        if seat == "agenda" and u.get("jgold"): u["group"] = u["jgold"]["series"]
    path = lambda v, m: generic.path(seat, v, m)
    fn = mod.probs if seat == "items" else mod.score
    return us, path, fn


def load(p):
    if not p.exists(): return None
    return {r["key"]: r for r in map(json.loads, open(p)) if "err" not in r}


def kappa_at(cfg_scores, us, ref, t, choice):
    G = [u for u in us if u["refs"].get(ref) is not None and u["key"] in cfg_scores]
    if choice:
        none = "없음"
        def pred(pr):
            b = max(pr, key=pr.get); return b if b == none or pr[b] >= t else none
        p = [pred(cfg_scores[u["key"]]) for u in G]
    else:
        p = [cfg_scores[u["key"]] >= t for u in G]
    y = [u["refs"][ref] for u in G]
    return dec.kappa(p, y), dec.agree(p, y), len(G)


def tune_t(cfg_scores, us, ref, choice):
    grid = [i / 40 for i in range(41)] if not choice else [i / 20 for i in range(20)]
    best = max(((kappa_at(cfg_scores, us, ref, t, choice)[0] or -1, t) for t in grid))
    return best[1], best[0]


def run(seat):
    us, path, fn = seat_units(seat); choice = seat in CHOICE; ref = TARGET[seat]
    singles = {}
    for v in VARIANTS[seat]:
        for m in dec.MODELS:
            R = load(path(v, m))
            if not R or sum(u["key"] in R for u in us) < 0.97 * len(us): continue
            singles[(v, m)] = {"s": {u["key"]: fn(u, R[u["key"]], v) for u in us if u["key"] in R},
                               "cost": st.mean(r["cost"] for r in R.values()), "lat": {k: r["s"] for k, r in R.items()}}
    name = lambda members: " + ".join(f"{m.split('/')[-1]}[{v}]" for v, m in members)

    def scores(members):
        if choice:
            sc = {}
            for u in us:
                if not all(u["key"] in singles[x]["s"] for x in members): continue
                ds = [singles[x]["s"][u["key"]] for x in members]
                sc[u["key"]] = {o: sum(d.get(o, 0) for d in ds) / len(ds) for o in ds[0]}
            return sc
        return {u["key"]: sum(singles[x]["s"][u["key"]] for x in members) / len(members) for u in us if all(u["key"] in singles[x]["s"] for x in members)}
    # 앙상블 후보: 전체 표본 κ 가 아니라 단일 설정의 첫 분할 튜닝 κ 상위 6 에서 만듭니다(보류를 보지 않게)
    tune0 = [u for u in us if half(u["group"], 0) == 0]
    single_rank = sorted(singles, key=lambda x: -tune_t(scores((x,)), tune0, ref, choice)[1])[:6]
    cfgs = [(x,) for x in singles] + [c for k in (2, 3) for c in itertools.combinations(single_rank, k)]
    S = {c: scores(c) for c in cfgs}
    meta = {c: {"cost_1k": 1000 * sum(singles[x]["cost"] for x in c), "p50": dec.p50([max(singles[x]["lat"].get(k, 0) for x in c) for k in S[c]])} for c in cfgs}
    per = {c: {"kt": [], "kh": [], "t": [], "extra": {}} for c in cfgs}
    chosen_runs, luna_runs = [], []
    others = ["luna", "sol∧sonnet"] if seat in ("verify", "pairs") else ["luna"] + (["sol"] if ref == "gold" else [])
    for seed in range(SPLITS):
        tune = [u for u in us if half(u["group"], seed) == 0]; hold = [u for u in us if half(u["group"], seed) == 1]
        res = {}
        for c in cfgs:
            t, kt = tune_t(S[c], tune, ref, choice)
            kh = kappa_at(S[c], hold, ref, t, choice)[0]
            res[c] = (kt, kh, t)
            per[c]["kt"].append(kt); per[c]["kh"].append(kh if kh is not None else 0); per[c]["t"].append(t)
            for o in others:
                per[c]["extra"].setdefault(o, []).append(kappa_at(S[c], hold, o, t, choice)[0] or 0)
        best = max(r[0] for r in res.values())
        pick = min((c for c in cfgs if res[c][0] >= best - 0.02), key=lambda c: (meta[c]["cost_1k"], meta[c]["p50"] or 0))
        chosen_runs.append((pick, res[pick][1], res[pick][0]))
        G = [u for u in hold if u["refs"].get("luna") is not None and u["refs"].get(ref) is not None]
        luna_runs.append(dec.kappa([u["refs"]["luna"] for u in G], [u["refs"][ref] for u in G]) or 0)
    from collections import Counter
    freq = Counter(name(c) for c, _, _ in chosen_runs)
    mean = lambda xs: sum(xs) / len(xs) if xs else None
    sd = lambda xs: st.pstdev(xs) if len(xs) > 1 else 0
    proc = [kh for _, kh, _ in chosen_runs]
    rows = [{"cfg": name(c), "n_models": len(c), "t_med": st.median(per[c]["t"]), "k_tune": mean(per[c]["kt"]), "k_hold": mean(per[c]["kh"]), "k_hold_sd": sd(per[c]["kh"]),
             "extra": {o: mean(v) for o, v in per[c]["extra"].items()}, **meta[c]} for c in cfgs]
    by = {r["cfg"]: r for r in rows}
    modal = freq.most_common(1)[0][0]
    # 확정 설정: 분할 20 번의 튜닝 κ 평균이 가장 높은 설정(0.02 안이면 싼 쪽). 보류 κ 는 그 설정의 분할별 보류 평균.
    bt = max(r["k_tune"] for r in rows)
    final = min((r for r in rows if r["k_tune"] >= bt - 0.02), key=lambda r: (r["cost_1k"], r["p50"] or 0))
    print(f"\n## {seat}  단위 {len(us)} · 묶음 {len({u['group'] for u in us})} · 목표={ref} · 묶음 단위 반반 분할 {SPLITS}회")
    print(f"luna↔{ref} 보류 κ 평균 {dec.fmt(mean(luna_runs))} (sd {dec.fmt(sd(luna_runs))})")
    print(f"선택 절차(분할마다 튜닝에서 고르고 보류에서 잼): 보류 κ 평균 {dec.fmt(mean(proc))} (sd {dec.fmt(sd(proc))}) · 튜닝 κ 평균 {dec.fmt(mean([k for _, _, k in chosen_runs]))} · 가장 자주 뽑힌 설정 {modal} ({freq[modal]}/{SPLITS})")
    f = final
    print(f"확정 설정: {f['cfg']} 문턱 {f['t_med']:.2f} · 보류 κ {dec.fmt(f['k_hold'])}±{dec.fmt(f['k_hold_sd'])} (튜닝 {dec.fmt(f['k_tune'])}) · ${f['cost_1k']:.3f}/천 건 · p50 {dec.fmt(f['p50'])}s · 그 외 보류 κ {', '.join(f'{k}={dec.fmt(v)}' for k, v in f['extra'].items())}")
    rows.sort(key=lambda r: -(r["k_hold"] or -1))
    pareto = [r for r in rows if not any(o["k_hold"] >= r["k_hold"] and o["cost_1k"] <= r["cost_1k"] and (o["p50"] or 0) <= (r["p50"] or 0) and o is not r
                                         and (o["k_hold"], o["cost_1k"], o["p50"]) != (r["k_hold"], r["cost_1k"], r["p50"]) for o in rows)]
    print("\n파레토(보류 κ 평균·$/천 건·p50)")
    print("| 설정 | 문턱(중앙) | 보류 κ | 튜닝 κ | $/천 건 | p50 s | 그 외 보류 κ |\n|---|---|---|---|---|---|---|")
    for r in pareto[:10]:
        print(f"| {r['cfg']} | {r['t_med']:.2f} | {dec.fmt(r['k_hold'])}±{dec.fmt(r['k_hold_sd'])} | {dec.fmt(r['k_tune'])} | {r['cost_1k']:.3f} | {dec.fmt(r['p50'])} | {', '.join(f'{k}={dec.fmt(v)}' for k, v in r['extra'].items())} |")
    print("\n튜닝 κ 상위 8")
    print("| 설정 | 문턱(중앙) | 튜닝 κ | 보류 κ | $/천 건 | p50 s |\n|---|---|---|---|---|---|")
    for r in sorted(rows, key=lambda r: -r["k_tune"])[:8]:
        print(f"| {r['cfg']} | {r['t_med']:.2f} | {dec.fmt(r['k_tune'])} | {dec.fmt(r['k_hold'])} | {r['cost_1k']:.3f} | {dec.fmt(r['p50'])} |")
    json.dump({"seat": seat, "final": final, "procedure_hold": proc, "luna_hold": luna_runs, "chosen": [name(c) for c, _, _ in chosen_runs], "rows": rows},
              open(HERE / f"out/opt-{seat}.json", "w"), ensure_ascii=False, indent=1, default=str)


if __name__ == "__main__":
    for s in sys.argv[1:]: run(s)
