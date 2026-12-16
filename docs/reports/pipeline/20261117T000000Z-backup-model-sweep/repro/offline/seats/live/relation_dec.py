"""관계 자리(live/relate_inline)를 명제 쌍마다 choice(허용 종류·방향 + 없음)로 묻고 luna·sol 과 맞댑니다.

usage: relation_dec.py ask <variant> <model>...  |  relation_dec.py report <variant>
variant: v1 요약 원칙 | v2 운영 지시문 전문을 instructions 로 | v3 v2 + 종류마다 noul 을 따로(관계별 확률)
표본: luna·sol 어느 쪽이든 VALID 가 나온 쌍 전부 + 나머지에서 고정 시드로 뽑아 400 쌍.
"""
import json, re, sys, random, hashlib, collections, statistics as st
from common import CAP, MODELS, Store, decision_body, call_decision, pmap, kappa, agree, auc, best_threshold, p50, prompt
from relation_llm import RULES, CHECKS

BY_FIELD = {r["field"]: r for r in RULES.values()}
NONE = "없음"
NONE_DESC = "두 명제 사이에 회의가 실제로 말한 관계가 없다. 다른 대상이거나, 역할이 content·발화에 드러나지 않거나, 해석을 거쳐야 보이는 연결이거나, 같은 내용의 되풀이다"
V1_INS = ("회의에서 나온 두 명제 A·B 사이에 회의가 실제로 말한 관계가 있는지, 있다면 어느 종류·방향인지 고릅니다. "
          "관계는 두 명제가 같은 구체 대상을 가리키고, 이유·위험·원인·답변·실행·세부·진행이라는 역할이 content나 발화에 드러날 때만 성립합니다. "
          "같은 주제·같은 제품이라는 이유만으로는 잇지 않고, 해석을 거쳐야 보이는 연결은 없음입니다. 확신이 없으면 없음입니다.")
SYSTEM = re.split(r"\{\{\s*input\s*\}\}", prompt("live/relate_inline"))[0].rstrip()


def sample():
    P = json.load(open(f"{CAP}/relation-llm.json"))
    P = [p for p in P if all(r["luna"] and r["sol"] for r in p["rows"])]
    pos = [p for p in P if any(r["luna"] == "VALID" or r["sol"] == "VALID" for r in p["rows"])]
    neg = [p for p in P if p not in pos]
    random.Random(7).shuffle(neg)
    return pos + neg[:max(0, 400 - len(pos))], len(P)


def key(r, a):
    s, t = ("A", "B") if r["s"] == a else ("B", "A")
    return f"{r['field']} {s}→{t}", s, t


def gold(p, who):
    a = p["new"]
    v = [key(r, a)[0] for r in p["rows"] if r[who] == "VALID"]
    return v


def build(p, variant):
    a = p["new"]
    show = lambda x: f"{x['kind']} · {x['content']}\n발화: {x['quote']}"
    state = {"명제 A": show(p["p_new"]), "명제 B": show(p["p_partner"])}
    crit = {}
    for r in p["rows"]:
        k, s, t = key(r, a)
        rule = BY_FIELD[r["field"]]
        crit[k] = f"{s}가 출발 [s], {t}가 도착 [t]. {rule['definition']} {CHECKS[r['field']]} 아닌 것: {rule['counter_example']}"
    crit[NONE] = NONE_DESC
    base = V1_INS if variant == "v1" else SYSTEM.replace("candidates의 각 행", "아래 선택지 각각").strip()
    qs = {"rel": {"type": "choice", "instructions": base + "\n\n명제 A·B 사이에 성립하는 관계 하나를 고르거나, 없으면 없음을 고릅니다.", "criteria": crit}}
    if variant == "v3":
        for i, r in enumerate(p["rows"]):
            k, s, t = key(r, a)
            qs[f"n{i}"] = {"type": "noul", "instructions": SYSTEM + f"\n\n{s}를 [s], {t}를 [t]로 둡니다. {r['field']}: {CHECKS[r['field']]}",
                           "criteria": {"true": "VALID: " + crit[k], "false": "INVALID 또는 INSUFFICIENT"}}
    return state, qs


def ask(variant, models):
    store = Store(f"dec-relation-{variant}"); S, _ = sample()
    jobs = [decision_body(m, *build(p, variant)) for p in S for m in models]
    print("호출", len(jobs), flush=True)
    rs = pmap(lambda b: store.get_or(b, call_decision), jobs)
    print("실패", sum("err" in r for r in rs), f"${sum(r.get('cost', 0) for r in rs):.4f}")


def report(variant):
    store = Store(f"dec-relation-{variant}"); S, total = sample()
    GL = [gold(p, "luna") for p in S]; GS = [gold(p, "sol") for p in S]
    lab = lambda g: g[0] if g else NONE
    hit = lambda pred, g: (pred in g) if g else pred == NONE
    print(f"## 관계 {variant}  쌍 {len(S)}(전체 {total}) · luna 관계 있음 {sum(bool(g) for g in GL)} · sol {sum(bool(g) for g in GS)}")
    print(f"  기준선 luna↔sol 일치(같은 관계 하나라도 또는 둘 다 없음) {st.mean((bool(set(l) & set(s)) or (not l and not s)) for l, s in zip(GL, GS)):.3f}"
          f" · 있음/없음 κ {kappa([bool(g) for g in GL], [bool(g) for g in GS]):.3f}")
    for m in MODELS:
        R, lat, cost = [], [], 0
        for p, gl, gs in zip(S, GL, GS):
            b = decision_body(m, *build(p, variant))
            r = store.d.get(hashlib.sha1(json.dumps(b, sort_keys=True, ensure_ascii=False).encode()).hexdigest())
            if r is None: continue
            if "s" in r: lat.append(r["s"]); cost += r.get("cost", 0)
            a = (r.get("answers") or {}).get("rel")
            if variant == "v3" and r.get("answers"):
                ks = list(build(p, variant)[1]["rel"]["criteria"])[:-1]
                pv = [r["answers"].get(f"n{i}", {}).get("noul", 0) for i in range(len(ks))]
                a = {"choice": ks[pv.index(max(pv))] if max(pv) >= 0.5 else NONE, "probabilities": {NONE: 1 - max(pv)}}
            R.append((a, gl, gs))
        ok = [x for x in R if x[0] and "choice" in x[0]]
        if not ok: continue
        pr = [a["choice"] for a, _, _ in ok]
        has = [1 - a["probabilities"].get(NONE, 0) for a, _, _ in ok]
        bs = [bool(g) for _, _, g in ok]; bl = [bool(g) for _, g, _ in ok]
        bt = best_threshold(has, bs)
        print(f"  {m:32} n={len(ok):3} sol 일치 {st.mean(hit(x, g) for x, (_, _, g) in zip(pr, ok)):.3f} · luna 일치 {st.mean(hit(x, g) for x, (_, g, _) in zip(pr, ok)):.3f}"
              f" · 있음/없음 κ sol {kappa([x != NONE for x in pr], bs):.3f} luna {kappa([x != NONE for x in pr], bl):.3f} · 있음 AUC sol {auc(has, bs):.3f} luna {auc(has, bl):.3f}"
              f" · 종류 정확(둘 다 있음일 때 sol 집합 안) {st.mean(x in g for x, (_, _, g) in zip(pr, ok) if x != NONE and g) if any(x != NONE and g for x, (_, _, g) in zip(pr, ok)) else float('nan'):.2f}"
              f" · 최적문턱 {bt[1]:.2f}(κ {bt[2]:.3f}) · 있음 비율 {sum(x != NONE for x in pr)/len(pr):.2f} · 실패 {1-len(ok)/len(R):.1%} · p50 {p50(lat):.2f}s · ${cost/len(R)*1000:.3f}/천쌍")


if __name__ == "__main__":
    if sys.argv[1] == "ask": ask(sys.argv[2], sys.argv[3:] or MODELS)
    else: report(sys.argv[2])
