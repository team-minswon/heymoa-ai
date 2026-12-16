"""자리 공통 실행·보고. 자리 모듈은 units()·question(u, variant)·kind(variant)·score/pick 을 줍니다.

binary 자리: u["refs"] = {기준 이름: bool|None}, score(u, r, variant) -> float
choice 자리: u["refs"] = {기준 이름: str|None}, probs(u, r, variant) -> {선택지: 확률}, NONE 선택지 이름
"""
import json, statistics as st
from pathlib import Path

import dec

OUT = dec.HERE / "out"; OUT.mkdir(exist_ok=True)


def path(seat, variant, model): return OUT / f"{seat}-{variant}-{model.replace('/', '_')}.jsonl"


def ask(seat, us, question, variant, models):
    U = {u["key"]: u for u in us}
    for m in models:
        done, errs = dec.cached(path(seat, variant, m), list(U), lambda k: dec.decide(m, *question(U[k], variant)))
        print(f"{seat}/{variant} {m}: {len(done)} 실패 {errs} ${sum(r['cost'] for r in done.values()):.4f}", flush=True)


def load(seat, variant, model):
    p = path(seat, variant, model)
    if not p.exists(): return None
    return {r["key"]: r for r in map(json.loads, open(p)) if "err" not in r}


def baseline(us, a, b, binary):
    P = [u for u in us if u["refs"].get(a) is not None and u["refs"].get(b) is not None]
    x = [u["refs"][a] for u in P]; y = [u["refs"][b] for u in P]
    extra = f" ({a} 양성 {sum(map(bool, x))}, {b} 양성 {sum(map(bool, y))})" if binary else ""
    return f"{a}↔{b} 일치 {dec.fmt(dec.agree(x, y), 3)} κ={dec.fmt(dec.kappa(x, y))} n={len(P)}{extra}"


def report_binary(seat, us, score, variant, refs, tune_ref):
    """문턱은 tune_ref 에 맞춰 고르고 다른 기준에도 같은 문턱을 씁니다."""
    head = " | ".join(f"AUC↔{r} | 일치↔{r} | κ↔{r}" for r in refs)
    print(f"\n### {seat} / {variant}  (문턱은 {tune_ref} 기준 최적)\n| 모델 | n | 실패 | 문턱 | {head} | p50 s | $/건 |\n|---|---|---|---|" + "---|" * (3 * len(refs)) + "---|---|")
    rows = []
    for m in dec.MODELS:
        R = load(seat, variant, m)
        if R is None: continue
        K = [u for u in us if u["key"] in R]
        sc = {u["key"]: score(u, R[u["key"]], variant) for u in K}
        T = [u for u in K if u["refs"].get(tune_ref) is not None]
        acc, t, _ = dec.best_threshold([sc[u["key"]] for u in T], [u["refs"][tune_ref] for u in T]) if T else (None, 0.5, None)
        cells = []
        for r in refs:
            G = [u for u in K if u["refs"].get(r) is not None]
            s = [sc[u["key"]] for u in G]; y = [u["refs"][r] for u in G]; p = [x >= t for x in s]
            cells += [dec.fmt(dec.auc(s, y)), dec.fmt(dec.agree(p, y)), f"{dec.fmt(dec.kappa(p, y))} (교차 {dec.fmt(dec.cv_kappa(s, y))})"]
        lat = dec.p50([R[u["key"]]["s"] for u in K]); cost = st.mean(R[u["key"]]["cost"] for u in K) if K else 0
        rows.append(f"| {m} | {len(K)} | {len(us) - len(K)} | {dec.fmt(t)} | {' | '.join(cells)} | {dec.fmt(lat)} | {cost:.5f} |")
    print("\n".join(rows))


def report_choice(seat, us, probs, none, variant, refs, tune_ref):
    """예측 = 가장 높은 선택지. 그것이 none 이 아니어도 확률이 문턱 t 미만이면 none. t 는 tune_ref 기준."""
    head = " | ".join(f"일치↔{r} | κ↔{r}" for r in refs)
    print(f"\n### {seat} / {variant}  (none 문턱은 {tune_ref} 기준 최적)\n| 모델 | n | 실패 | 문턱 | {head} | p50 s | $/건 |\n|---|---|---|---|" + "---|" * (2 * len(refs)) + "---|---|")
    for m in dec.MODELS:
        R = load(seat, variant, m)
        if R is None: continue
        K = [u for u in us if u["key"] in R]
        P = {u["key"]: probs(u, R[u["key"]], variant) for u in K}

        def pred(k, t):
            pr = P[k]; b = max(pr, key=pr.get)
            return b if b == none or pr[b] >= t else none
        T = [u for u in K if u["refs"].get(tune_ref) is not None]
        best = max(((dec.kappa([pred(u["key"], t) for u in T], [u["refs"][tune_ref] for u in T]) or -1, t) for t in [i / 20 for i in range(20)]), default=(0, 0))
        t = best[1]; cells = []
        for r in refs:
            G = [u for u in K if u["refs"].get(r) is not None]
            p = [pred(u["key"], t) for u in G]; y = [u["refs"][r] for u in G]
            cells += [dec.fmt(dec.agree(p, y)), dec.fmt(dec.kappa(p, y))]
        lat = dec.p50([R[u["key"]]["s"] for u in K]); cost = st.mean(R[u["key"]]["cost"] for u in K) if K else 0
        print(f"| {m} | {len(K)} | {len(us) - len(K)} | {dec.fmt(t)} | {' | '.join(cells)} | {dec.fmt(lat)} | {cost:.5f} |")
