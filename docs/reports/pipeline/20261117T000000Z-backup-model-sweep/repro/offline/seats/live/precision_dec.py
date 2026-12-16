"""정밀 판정 자리(live/precision): 운영 그대로 돈 luna 판정(녹음 캡처) · sol(none) · 결정 모델 choice 를 맞댑니다.

usage: precision_dec.py sol                      → cap/precision-sol.jsonl
       precision_dec.py ask <variant> <model>... → cap/dec-precision-<variant>.jsonl
       precision_dec.py report <variant>
variant: v1 요약 지시 + 7지선다 | v2 운영 지시문 전문을 instructions 로 | v3 v2 + 버림 noul 을 따로 물음(버림 확률로 AUC)
"""
import json, re, sys, glob, hashlib, collections, statistics as st
from common import CAP, MODELS, Store, decision_body, call_decision, call_responses, pmap, kappa, agree, auc, best_threshold, p50

KO = {"DECISION": "결정", "ACTION_ITEM": "할 일", "ISSUE": "현안", "STATUS_REPORT": "현황", "INSIGHT": "인사이트"}
DESC = {"DECISION": "이 팀이 정한 것", "ACTION_ITEM": "누가 무엇을 할지(스스로 맡거나 맡긴 일, 회의 뒤 결과물을 만들거나 전하겠다는 말)",
        "ISSUE": "이 팀·이 제품에 지금 있는 문제·막힘", "STATUS_REPORT": "확인된 진행·결과", "INSIGHT": "이 회의를 떠나서도 쓸모 있는 원인·기준·교훈"}
DROP = ("후속 회의에서 다시 쓸 이 팀의 명제가 아니다: 회의 진행 안내·회의 중 조작, 받아들이는 말이 없는 외부 사람의 조언·권유·허락, "
        "투표 중 한 사람의 선호, 받아들이는 말 없는 제안·의견, 후보·선택지 나열, 다른 회사·지난 경험의 일화, 아직 생기지 않은 위험, 맞장구·단순한 질문")
V1_INS = ("앞 단계가 방금 말해진 발화에서 뽑은 명제를 발화와 맞대어 판정합니다. 앞 단계는 놓치지 않는 쪽으로 뽑아 잡음이 섞여 있습니다. "
          "버리는 것은 분명히 해당할 때만이고 애매하면 유지입니다. 잘못 버린 결정·할 일은 아무도 다시 찾지 못합니다. "
          "스스로 맡겠다는 말이나 진행자가 맡기는 말은 받아들이는 말이 없어도 할 일입니다.")


def text_of(sse):
    for line in sse.split("\n"):
        if line.startswith("data: ") and '"response.completed"' in line:
            r = json.loads(line[6:])["response"]
            return "".join(c["text"] for o in r["output"] if o["type"] == "message" for c in o["content"] if c["type"] == "output_text")


def calls():
    out, seen = [], set()
    for path in (f"{CAP}/precision-record.jsonl", f"{CAP}/precision-replay.jsonl"):
        for l in open(path):
            r = json.loads(l); q = json.loads(r["req"])
            if "명제 판정자" not in q["input"][0]["content"]: continue
            user = q["input"][1]["content"]
            if user in seen: continue
            seen.add(user)
            try: luna = {v["item"]: v for v in json.loads(text_of(r["resp"]))["verdicts"]}
            except Exception: luna = None
            out.append({"req": q, "user": user, "luna": luna, "src": path.split("-")[-1][:-6]})
    return out


def items(c):
    win, rest = c["user"].split("## 이번 발화\n", 1)
    batch, its = rest.split("## 판정할 명제\n", 1)
    res = []
    for line in its.strip().split("\n"):
        m = re.match(r"^(\d+)\. (\w+) · 근거 \[([^\]]*)\] · (.*)$", line)
        if m: res.append({"n": int(m.group(1)), "kind": m.group(2), "ev": m.group(3), "content": m.group(4), "line": line})
    return win.replace("## 앞 맥락\n", "").strip(), batch.strip(), res


def label(v, kind):
    if v is None: return None
    if v["verdict"] == "DROP": return "DROP"
    if v["verdict"] == "RECLASSIFY" and v.get("kind") and v["kind"] != kind: return v["kind"]
    return "KEEP"


def sol_body(c):
    q = dict(c["req"]); q = {k: v for k, v in q.items() if k not in ("stream", "prompt_cache_key")}
    return dict(q, model="openai/gpt-6-sol", reasoning={"effort": "none"})


def run_sol():
    store = Store("precision-sol"); C = calls()
    rs = pmap(lambda c: store.get_or(sol_body(c), call_responses), C)
    print("호출", len(C), "실패", sum(not r.get("parsed") for r in rs), f"${sum(r.get('cost', 0) for r in rs):.3f}")


def sol_of(store, c):
    h = hashlib.sha1(json.dumps(sol_body(c), sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    r = store.d.get(h)
    return {v["item"]: v for v in r["parsed"]["verdicts"]} if r and r.get("parsed") else None


def options(kind):
    o = {"유지": f"이 명제는 {KO[kind]}({DESC[kind]})로 맞고 남길 명제다"}
    for k in KO:
        if k != kind: o[f"{KO[k]}로"] = f"남길 명제이지만 종류가 틀렸다. {KO[k]}: {DESC[k]}"
    o["버림"] = DROP
    return o


def from_choice(ch, kind):
    if ch == "유지": return "KEEP"
    if ch == "버림": return "DROP"
    return next(k for k in KO if f"{KO[k]}로" == ch)


SYSTEM = None


def question_set(c, variant):
    global SYSTEM
    SYSTEM = c["req"]["input"][0]["content"]
    win, batch, its = items(c)
    state = {"앞 맥락": win or "(없음)", "이번 발화": batch}
    qs = {}
    for it in its:
        base = SYSTEM if variant in ("v2", "v3") else V1_INS
        ins = f"{base}\n\n판정할 명제: {it['line']}\n이 명제를 어떻게 판정합니까?"
        qs[f"q{it['n']}"] = {"type": "choice", "instructions": ins, "criteria": options(it["kind"])}
        if variant == "v3":
            qs[f"d{it['n']}"] = {"type": "noul", "instructions": f"{SYSTEM}\n\n판정할 명제: {it['line']}\n이 명제를 버려야 합니까(DROP)?",
                                 "criteria": {"true": DROP, "false": "남길 명제다(종류가 맞든 틀리든)"}}
    return state, qs, its


def ask(variant, models):
    store = Store(f"dec-precision-{variant}"); jobs = []
    for c in calls():
        state, qs, _ = question_set(c, variant)
        keys = list(qs)
        for i in range(0, len(keys), 16):
            for m in models: jobs.append(decision_body(m, state, {k: qs[k] for k in keys[i:i + 16]}))
    print("호출", len(jobs), flush=True)
    rs = pmap(lambda b: store.get_or(b, call_decision), jobs)
    print("실패", sum("err" in r for r in rs), f"${sum(r.get('cost', 0) for r in rs):.4f}")


def report(variant):
    store = Store(f"dec-precision-{variant}"); sols = Store("precision-sol")
    data = collections.defaultdict(list); lat = collections.defaultdict(list); cost = collections.Counter()
    gold = []
    for c in calls():
        state, qs, its = question_set(c, variant)
        sv = sol_of(sols, c)
        G = {it["n"]: (label(c["luna"].get(it["n"]) if c["luna"] else None, it["kind"]), label(sv.get(it["n"]) if sv else None, it["kind"])) for it in its}
        gold += [g for g in G.values()]
        keys = list(qs)
        for i in range(0, len(keys), 16):
            for m in MODELS:
                b = decision_body(m, state, {k: qs[k] for k in keys[i:i + 16]})
                h = hashlib.sha1(json.dumps(b, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
                r = store.d.get(h)
                if r is None: continue
                if "s" in r: lat[m].append(r["s"]); cost[m] += r.get("cost", 0)
                for it in its:
                    if f"q{it['n']}" not in b["questions"]: continue
                    a = (r.get("answers") or {}).get(f"q{it['n']}")
                    d = (r.get("answers") or {}).get(f"d{it['n']}")
                    data[m].append((G[it["n"]], it["kind"], a, d))
    L = [g[0] for g in gold]; S = [g[1] for g in gold]
    both = [(l, s) for l, s in zip(L, S) if l and s]
    dist = lambda xs: dict(collections.Counter(("KEEP" if x == "KEEP" else "DROP" if x == "DROP" else "RECL") for x in xs))
    print(f"## 정밀 판정 {variant}  문항 {len(gold)}  luna {dist([x for x in L if x])}  sol {dist([x for x in S if x])}")
    print(f"  기준선 luna↔sol n={len(both)} 일치 {agree(*zip(*both)):.3f} κ {kappa(*map(list, zip(*both))):.3f}"
          f"  버림 일치 {agree([l == 'DROP' for l, _ in both], [s == 'DROP' for _, s in both]):.3f} κ {kappa([l == 'DROP' for l, _ in both], [s == 'DROP' for _, s in both]):.3f}")
    for m in MODELS:
        R = data.get(m)
        if not R: continue
        ok = [x for x in R if x[2] and "choice" in x[2]]
        pr = [from_choice(a["choice"], k) for _, k, a, _ in ok]
        gs = [g[1] for g, _, _, _ in ok]; gl = [g[0] for g, _, _, _ in ok]
        okS = [(p, s) for p, s in zip(pr, gs) if s]; okL = [(p, l) for p, l in zip(pr, gl) if l]
        pdrop = [(a["probabilities"].get("버림", 0) if variant != "v3" or not d else d.get("noul", 0)) for _, _, a, d in ok]
        line = (f"  {m:32} n={len(ok):3} sol 일치 {agree(*zip(*okS)):.3f} κ {kappa(*map(list, zip(*okS))):.3f} · luna 일치 {agree(*zip(*okL)):.3f} κ {kappa(*map(list, zip(*okL))):.3f}"
                f" · 버림률 {sum(p == 'DROP' for p in pr)/len(pr):.3f} · 버림 AUC sol {auc(pdrop, [s == 'DROP' for s in gs]):.3f} luna {auc(pdrop, [l == 'DROP' for l in gl]):.3f}")
        bt = best_threshold(pdrop, [s == "DROP" for s in gs])
        conf = st.mean(max(a["probabilities"].values()) for _, _, a, _ in ok)
        print(line + f" · 버림 최적문턱 {bt[1]:.2f}(κ {bt[2]:.3f}) · 평균확신 {conf:.2f} · 실패 {1 - len(ok)/len(R):.1%} · p50 {p50(lat[m]):.2f}s · ${cost[m]/len(R)*1000:.3f}/천문항")


if __name__ == "__main__":
    a = sys.argv[1]
    if a == "sol": run_sol()
    elif a == "ask": ask(sys.argv[2], sys.argv[3:] or MODELS)
    else: report(sys.argv[2])
