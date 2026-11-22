"""실시간 네 자리의 최적 설정을 캐시만으로 고릅니다. 회의 단위로 튜닝·보류를 나눠, 튜닝에서 고르고 보류에서 확인합니다.

usage: optimize.py   → cap/optimize.txt, cap/optimize.json
축: 질문 형식(v1~v3) × 모델 하나 또는 튜닝 상위 모델의 2~3개 앙상블(확률 평균) × 문턱. 목표는 sol 과의 κ.
"""
import json, hashlib, itertools, collections, statistics as st, sys
from common import CAP, MODELS, Store, decision_body, kappa, agree, p50

H = lambda b: hashlib.sha1(json.dumps(b, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
TH = [i / 100 for i in range(2, 99, 2)]


def half(meeting):
    return "tune" if int(hashlib.sha1(meeting.encode()).hexdigest(), 16) % 2 == 0 else "hold"




# ---------- 자리별 문항 적재: item = {meeting, sol, luna, kind?, preds{(variant, model): {...}}, cost{..}, s{..}} ----------
def load_precision():
    import precision_dec as P
    sols = Store("precision-sol"); items = {}
    for v in ("v1", "v2", "v3"):
        store = Store(f"dec-precision-{v}")
        for c in P.calls():
            meeting = c["req"]["prompt_cache_key"].split(":")[-1]
            state, qs, its = P.question_set(c, v); sv = P.sol_of(sols, c)
            keys = list(qs)
            for i in range(0, len(keys), 16):
                for m in MODELS:
                    b = decision_body(m, state, {k: qs[k] for k in keys[i:i + 16]}); r = store.d.get(H(b))
                    if not r or "answers" not in r: continue
                    inb = [it for it in its if f"q{it['n']}" in b["questions"]]
                    for it in inb:
                        k = (c["user"], it["n"])
                        x = items.setdefault(k, {"meeting": meeting, "kind": it["kind"], "luna": P.label(c["luna"].get(it["n"]), it["kind"]) if c["luna"] else None,
                                                 "sol": P.label(sv.get(it["n"]), it["kind"]) if sv else None, "p": {}, "cost": {}, "s": {}})
                        a = r["answers"].get(f"q{it['n']}"); d = r["answers"].get(f"d{it['n']}")
                        if not a: continue
                        probs = {P.from_choice(ch, it["kind"]): pv for ch, pv in a["probabilities"].items()}
                        drop = d["noul"] if d else probs.get("DROP", 0)
                        x["p"][(v, m)] = (probs, drop); x["cost"][(v, m)] = r["cost"] / len(inb); x["s"][(v, m)] = r["s"]
    return [x for x in items.values() if x["sol"] and x["luna"]]


def pred_precision(probs_list, t):
    """버림 확률 평균이 문턱 이상이면 DROP, 아니면 DROP 을 뺀 확률 평균의 최댓값."""
    drop = st.mean(d for _, d in probs_list)
    if drop >= t: return "DROP"
    acc = collections.Counter()
    for pr, _ in probs_list:
        for k, v in pr.items():
            if k != "DROP": acc[k] += v
    return acc.most_common(1)[0][0] if acc else "KEEP"


def load_noul_status(seat):
    import agenda_dec as A
    items = {}
    for v in ("v1", "v2"):
        store = Store(f"dec-agenda-{v}")
        for x in A.instances():
            if x["seat"] != seat: continue
            state, qs = A.questions(x, v); n = A.CHUNKS.get(v, 16)
            for i in range(0, len(qs), n):
                part = qs[i:i + n]
                for m in MODELS:
                    b = decision_body(m, state, {k: q for k, q, _ in part}); r = store.d.get(H(b))
                    if not r or "answers" not in r: continue
                    for k, q, g in part:
                        a = r["answers"].get(k)
                        if not a: continue
                        it = items.setdefault((seat, g["kind"], x["meeting"], x["cut"], k), {"meeting": x["meeting"], "kind": g["kind"], "sol": g["sol"], "luna": g["luna"], "p": {}, "cost": {}, "s": {}})
                        it["p"][(v, m)] = a["noul"] if g["kind"] == "status" else a["probabilities"]
                        it["cost"][(v, m)] = r["cost"] / len(part); it["s"][(v, m)] = r["s"]
    return list(items.values())


def load_relation():
    import relation_dec as R
    S, _ = R.sample(); items = []
    for p in S:
        it = {"meeting": p["meeting"], "sol": R.gold(p, "sol"), "luna": R.gold(p, "luna"), "p": {}, "cost": {}, "s": {}}
        for v in ("v1", "v2", "v3"):
            store = Store(f"dec-relation-{v}")
            for m in MODELS:
                st_, qs = R.build(p, v); b = decision_body(m, st_, qs); r = store.d.get(H(b))
                if not r or "answers" not in r or "rel" not in r["answers"]: continue
                probs = dict(r["answers"]["rel"]["probabilities"])
                if v == "v3":  # 행별 noul 로 종류 확률을 만들고 없음 = 1 - 최댓값
                    ks = list(qs["rel"]["criteria"])[:-1]
                    pv = [r["answers"].get(f"n{i}", {}).get("noul", 0) for i in range(len(ks))]
                    probs = dict(zip(ks, pv)); probs[R.NONE] = 1 - max(pv)
                it["p"][(v, m)] = probs; it["cost"][(v, m)] = r["cost"]; it["s"][(v, m)] = r["s"]
        items.append(it)
    return items


# ---------- 자리별 예측·점수 ----------
def score(seat, X, cfg):
    """cfg = (variant, models tuple, t). (κ, 부가 지표) 를 돌려줍니다. 답을 못 받은 문항이 5% 를 넘는 조합은 버립니다(실패도 운영 비용입니다)."""
    v, ms, t = cfg
    n0 = len(X)
    X = [x for x in X if all((v, m) in x["p"] for m in ms)]
    if len(X) < 10 or len(X) < 0.95 * n0: return None
    if seat == "precision":
        pr = [pred_precision([x["p"][(v, m)] for m in ms], t) for x in X]
        gs = [x["sol"] for x in X]
        keepers = [(p, x) for p, x in zip(pr, X) if x["luna"] != "DROP" and (x["luna"] if x["luna"] not in ("KEEP",) else x["kind"]) in ("DECISION", "ACTION_ITEM")]
        loss = sum(p == "DROP" for p, _ in keepers) / max(1, len(keepers))
        sol_loss = sum(x["sol"] == "DROP" for _, x in keepers) / max(1, len(keepers))
        return kappa(pr, gs), {"n": len(X), "버림률": sum(p == "DROP" for p in pr) / len(pr), "재현손실": loss, "sol재현손실": sol_loss,
                               "버림κ": kappa([p == "DROP" for p in pr], [g == "DROP" for g in gs]), "luna κ": kappa(pr, [x["luna"] for x in X])}
    if seat in ("closing", "status-live", "status-final"):
        pr = [st.mean(x["p"][(v, m)] for m in ms) >= t for x in X]
        return kappa(pr, [x["sol"] for x in X]), {"n": len(X), "luna κ": kappa(pr, [x["luna"] for x in X])}
    if seat.startswith("member"):
        pr = []
        for x in X:
            acc = collections.Counter()
            for m in ms:
                for k, val in x["p"][(v, m)].items(): acc[k] += val
            pr.append(acc.most_common(1)[0][0])
        lab = lambda x, i: f"{x['meeting']}|{i}"
        return kappa([lab(x, p) for x, p in zip(X, pr)], [lab(x, x["sol"]) for x in X]), {"n": len(X), "luna κ": kappa([lab(x, p) for x, p in zip(X, pr)], [lab(x, x["luna"]) for x in X])}
    if seat == "relation":
        from relation_dec import NONE
        pr = []
        for x in X:
            acc = collections.Counter()
            for m in ms:
                for k, val in x["p"][(v, m)].items(): acc[k] += val / len(ms)
            has = 1 - acc.get(NONE, 0)
            pr.append(NONE if has < t else max((k for k in acc if k != NONE), key=acc.get, default=NONE))
        def glab(p, g): return NONE if not g else (p if p in g else g[0])
        gs = [glab(p, x["sol"]) for p, x in zip(pr, X)]; gl = [glab(p, x["luna"]) for p, x in zip(pr, X)]
        return kappa(pr, gs), {"n": len(X), "있음κ": kappa([p != NONE for p in pr], [bool(x["sol"]) for x in X]), "luna κ": kappa(pr, gl)}


def baseline(seat, X):
    """luna↔sol κ (같은 지표 정의)."""
    if seat == "precision": return kappa([x["luna"] for x in X], [x["sol"] for x in X])
    if seat in ("closing", "status-live", "status-final"): return kappa([x["luna"] for x in X], [x["sol"] for x in X])
    if seat.startswith("member"):
        return kappa([f"{x['meeting']}|{x['luna']}" for x in X], [f"{x['meeting']}|{x['sol']}" for x in X])
    from relation_dec import NONE
    lab = lambda g: g[0] if g else NONE
    return kappa([NONE if not x["luna"] else (x["luna"][0] if not (set(x["luna"]) & set(x["sol"])) else sorted(set(x["luna"]) & set(x["sol"]))[0]) for x in X],
                 [NONE if not x["sol"] else (sorted(set(x["luna"]) & set(x["sol"]))[0] if set(x["luna"]) & set(x["sol"]) else x["sol"][0]) for x in X])


MODE = "argmax"
import os
SINGLES = os.environ.get("SINGLES") == "1"


def pos_scores(seat, X, v, ms):
    """양성(버림·DONE·관계 있음) 점수와 sol 양성 여부."""
    from relation_dec import NONE
    X = [x for x in X if all((v, m) in x["p"] for m in ms)]
    if seat == "precision": return [st.mean(x["p"][(v, m)][1] for m in ms) for x in X], [x["sol"] == "DROP" for x in X]
    if seat == "relation": return [1 - st.mean(x["p"][(v, m)].get(NONE, 0) for m in ms) for x in X], [bool(x["sol"]) for x in X]
    return [st.mean(x["p"][(v, m)] for m in ms) for x in X], [bool(x["sol"]) for x in X]


def rate_threshold(seat, X, v, ms):
    """예측 양성 비율이 튜닝 셋 sol 양성 비율과 같아지는 문턱입니다."""
    sc, y = pos_scores(seat, X, v, ms)
    if not sc: return 0.5
    k = round(sum(y))
    s = sorted(sc, reverse=True)
    return s[k - 1] if 0 < k <= len(s) else 1.01


def cost_lat(X, cfg):
    v, ms, _ = cfg
    X = [x for x in X if all((v, m) in x["p"] for m in ms)]
    cost = sum(x["cost"][(v, m)] for x in X for m in ms) / len(X) * 1000
    lat = max(p50([x["s"][(v, m)] for x in X]) for m in ms)  # 앙상블은 병렬 호출, 가장 느린 것의 p50
    return cost, lat


def search(seat, X):
    tune = [x for x in X if half(x["meeting"]) == "tune"]; hold = [x for x in X if half(x["meeting"]) == "hold"]
    variants = sorted({v for x in X for v, _ in x["p"]})
    thresholds = TH if seat in ("precision", "closing", "status-live", "status-final", "relation") else [None]
    singles = []
    for v in variants:
        for m in MODELS:
            best = None
            for t in (thresholds if MODE == "argmax" or thresholds == [None] else [rate_threshold(seat, tune, v, (m,))]):
                s = score(seat, tune, (v, (m,), t))
                if s and (best is None or s[0] > best[0]): best = (s[0], t)
            if best: singles.append((best[0], v, m, best[1]))
    singles.sort(reverse=True)
    cands = [(k, (v, (m,), t)) for k, v, m, t in singles]
    for v in variants:
        top = [m for k, vv, m, t in singles if vv == v][:5]
        for r in ((2, 3) if not SINGLES else ()):
            for ms in itertools.combinations(top, r):
                best = None
                for t in (thresholds if MODE == "argmax" or thresholds == [None] else [rate_threshold(seat, tune, v, ms)]):
                    s = score(seat, tune, (v, ms, t))
                    if s and (best is None or s[0] > best[0]): best = (s[0], t)
                if best: cands.append((best[0], (v, ms, best[1])))
    cands.sort(key=lambda c: -c[0])
    rows = []
    for k_tune, cfg in cands:
        h = score(seat, hold, cfg)
        if not h: continue
        c, l = cost_lat(X, cfg)
        rows.append({"cfg": cfg, "tune": k_tune, "hold": h[0], "extra": h[1], "cost": c, "p50": l})
    return rows, baseline(seat, tune), baseline(seat, hold), len(tune), len(hold), len({x['meeting'] for x in tune}), len({x['meeting'] for x in hold})


def pick(rows, tol=0.02):
    """튜닝 κ 최고에서 tol 안이면 모델 수가 적은 쪽, 그다음 싼 쪽, 빠른 쪽. 튜닝 표본이 작아 0.02 차이는 잡음입니다."""
    top = max(r["tune"] for r in rows)
    near = [r for r in rows if r["tune"] >= top - tol]
    return min(near, key=lambda r: (len(r["cfg"][1]), r["cost"], r["p50"]))


def pareto(rows):
    out = []
    for r in rows:
        if not any(o["tune"] >= r["tune"] and o["cost"] <= r["cost"] and o["p50"] <= r["p50"] and o is not r and
                   (o["tune"] > r["tune"] or o["cost"] < r["cost"] or o["p50"] < r["p50"]) for o in rows):
            out.append(r)
    return sorted(out, key=lambda r: r["cost"])


def fmt(cfg):
    v, ms, t = cfg
    name = "+".join(m.split("/")[-1] for m in ms)
    return f"{v} {name}" + (f" 문턱 {t:.2f}" if t is not None else "")


def swapped(seat, X):
    """튜닝·보류를 바꿔 다시 고른 설정과 그 보류 κ 입니다. 고르는 절차가 안정한지 봅니다."""
    global half
    orig = half
    half = lambda m: "hold" if orig(m) == "tune" else "tune"
    try:
        rows, *_ = search(seat, X)
        return pick(rows)
    finally:
        half = orig


def main():
    global MODE
    if len(sys.argv) > 1: MODE = sys.argv[1]
    seats = {"precision": load_precision(), "closing": [x for x in load_noul_status("closing") if x["kind"] == "status"],
             "relation": load_relation()}
    agenda_m = []
    for s in ("live", "final", "closing"):
        agenda_m += [dict(x, meeting=x["meeting"] + "|" + s) for x in load_noul_status(s) if x["kind"] == "member"]
    # 회의 이름에 자리를 붙여도 나누기는 회의 단위여야 해서 half() 는 앞부분만 봅니다
    seats["member"] = agenda_m
    global half
    base_half = half
    half = lambda m: base_half(m.split("|")[0])
    out = {}
    for seat, X in seats.items():
        rows, bt, bh, nt, nh, mt, mh = search(seat, X)
        best = pick(rows)
        out[seat] = {"best": best, "pareto": pareto(rows), "baseline": (bt, bh), "n": (nt, nh, mt, mh), "top": rows[:8]}
        ex = ", ".join(f"{k} {v:.3f}" if isinstance(v, float) else f"{k} {v}" for k, v in best["extra"].items())
        print(f"\n### {seat}  튜닝 {nt}문항/{mt}회의 · 보류 {nh}문항/{mh}회의 · luna↔sol κ 튜닝 {bt:.3f} 보류 {bh:.3f}")
        print(f"  최종: {fmt(best['cfg'])} · 보류 κ {best['hold']:.3f}(튜닝 {best['tune']:.3f}) · ${best['cost']:.3f}/천건 · p50 {best['p50']:.2f}s · luna 대비 +{best['hold'] - bh:.3f} · {ex}")
        sw = swapped(seat, X)
        print(f"  (반을 바꿔 다시 고르면: {fmt(sw['cfg'])} · 보류 κ {sw['hold']:.3f}(튜닝 {sw['tune']:.3f}))")
        print("  튜닝 상위 8:")
        for r in rows[:8]:
            print(f"    {fmt(r['cfg']):60} 튜닝 {r['tune']:.3f} 보류 {r['hold']:.3f} ${r['cost']:.3f} p50 {r['p50']:.2f}s")
        print("  파레토(튜닝 κ·비용·p50):")
        for r in pareto(rows):
            print(f"    {fmt(r['cfg']):60} 튜닝 {r['tune']:.3f} 보류 {r['hold']:.3f} ${r['cost']:.3f} p50 {r['p50']:.2f}s")
        if seat == "precision":
            print("  재현 손실(luna 가 남긴 결정·할 일을 버리는 비율) 문턱별, 최종 모델 조합:")
            v, ms, _ = best["cfg"]
            for t in (0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8):
                s = score(seat, [x for x in X if half(x["meeting"]) == "hold"], (v, ms, t))
                print(f"    문턱 {t:.1f}: 보류 κ {s[0]:.3f} 버림률 {s[1]['버림률']:.3f} 재현손실 {s[1]['재현손실']:.3f} (sol {s[1]['sol재현손실']:.3f})")
    json.dump({k: {"best": {**v["best"], "cfg": fmt(v["best"]["cfg"])}, "baseline": v["baseline"], "n": v["n"]} for k, v in out.items()},
              open(f"{CAP}/optimize-{MODE}{'-single' if SINGLES else ''}.json", "w"), ensure_ascii=False, indent=1, default=str)


if __name__ == "__main__":
    main()
