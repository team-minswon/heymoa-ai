"""채점 판정자 자리 개선판: 질문 형식(v1 원형·v2 상태 분리·v3 실패 사다리)을 바꿔 LLM 판정자와 맞댑니다.

usage: judge_seat2.py <variant> <model>...   (variant: v2|v3)
"""
import json, os, re, sys, time, hashlib, statistics as st, urllib.request, concurrent.futures as cf
KEY = os.environ["HEYMOA_EXPERIMENT_KEY"]
L = ("claude-sonnet-5", "gpt-6-sol", "qwen4-max")
J = {}
for n in L:
    for l in open(f"sum-judge-{n}.jsonl"):
        r = json.loads(l); k = hashlib.sha1(r["human"].encode()).hexdigest()
        J.setdefault(k, {"system": r["system"], "human": r["human"]})[n] = r["grade"]
items = [dict(v, h=k) for k, v in J.items() if all(isinstance(v.get(n), int) for n in L)]

def sections(human):
    parts = re.split(r"^## (.+)$", human, flags=re.M)
    return {parts[i].strip(): parts[i + 1].strip() for i in range(1, len(parts) - 1, 2) if parts[i + 1].strip()}

def baselines(system):
    base = re.split(r"## (?:이 자리의 등급 기준선|Grade baseline for this seat)", system, maxsplit=1)[1].split("\n## ")[0]
    return [re.sub(r"^- \d: ", "", x) for x in base.strip().split("\n") if re.match(r"^- \d: ", x)][:5]

def state_of(it):
    s = sections(it["human"])
    target = s.pop("판정할 산출", "")
    return {"판정할 산출": target, **s}

LADDER = {
    "g1": "판정할 산출에 명제·전사 어디에도 없는 내용이 있거나, 번복·철회된 결론을 최종으로 적었는가?",
    "g2": "판정할 산출에 명제·전사와 다르게 옮긴 곳이 둘 이상이거나, 명제·전사로 뒷받침되지 않는 문장이 있는가?",
    "g3": "판정할 산출이 명제 하나의 내용(담당·기한·결론)을 틀리게 옮겼거나 핵심 하나를 빠뜨렸는가?",
    "g4": "판정할 산출의 내용과 범위는 맞지만 문장이 길거나 어색해 다듬어야 하는가?",
}

def body(variant, model, it):
    if variant == "v2":
        q = {"g": {"type": "score", "instructions": "판정할 산출(회의 요약 문장)을 명제·전사·안건과 맞대어, 요약 화면에 그대로 실을 수 있는 정도를 등급으로 매긴다. 맥락에 없는 사실을 근거로 삼지 않는다.", "criteria": baselines(it["system"])}}
    else:
        q = {k: {"type": "noul", "instructions": v} for k, v in LADDER.items()}
    return {"model": model, "state": state_of(it), "questions": q, "provider": {"data_collection": "deny"}}

def grade_of(variant, ans):
    if variant == "v2":
        return ans["g"]["score"] + 1
    p = [ans[k]["noul"] for k in ("g1", "g2", "g3", "g4")]
    ev, rest = 0.0, 1.0
    for g, pk in enumerate(p, 1):
        ev += g * rest * pk; rest *= 1 - pk
    return ev + 5 * rest

def ask(variant, model, it):
    req = urllib.request.Request("https://openrouter.ai/api/alpha/decisions", json.dumps(body(variant, model, it)).encode(), {"Authorization": "Bearer " + KEY, "Content-Type": "application/json"})
    t = time.time()
    try:
        d = json.load(urllib.request.urlopen(req, timeout=120))
        return {"h": it["h"], "ev": grade_of(variant, d["answers"]), "raw": d["answers"], "s": time.time() - t, "cost": d.get("usage", {}).get("cost") or 0}
    except urllib.error.HTTPError as e:
        return {"h": it["h"], "err": f"HTTP{e.code} {e.read().decode()[:120]}"}
    except Exception as e:
        return {"h": it["h"], "err": repr(e)[:120]}

def auc(s, y):
    P = [a for a, b in zip(s, y) if b]; N = [a for a, b in zip(s, y) if not b]
    return sum((p > n) + 0.5 * (p == n) for p in P for n in N) / len(P) / len(N)

if __name__ == "__main__":
    variant, models = sys.argv[1], sys.argv[2:]
    for m in models:
        with cf.ThreadPoolExecutor(6) as ex: res = list(ex.map(lambda it: ask(variant, m, it), items))
        json.dump(res, open(f"judge-seat-{variant}-{m.replace('/', '_')}.json", "w"), ensure_ascii=False)
        ok = [(it, r) for it, r in zip(items, res) if "err" not in r]
        errs = [r["err"] for r in res if "err" in r]
        if not ok: print(f"{m:34} 전부 실패: {errs[0]}"); continue
        med = [st.median(it[o] for o in L) for it, _ in ok]; ev = [r["ev"] for _, r in ok]
        print(f"{variant} {m:34} n={len(ok)} rho={st.correlation(ev, med, method='ranked'):.2f} auc5={auc(ev, [x == 5 for x in med]):.2f} auc_le2={auc([-e for e in ev], [x <= 2 for x in med]):.2f} 실패={len(errs)} p50={st.median(r['s'] for _, r in ok):.2f}s ${sum(r['cost'] for _, r in ok):.4f}", flush=True)
