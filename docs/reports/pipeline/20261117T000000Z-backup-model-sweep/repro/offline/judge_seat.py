"""채점 판정자 자리: 결정 모델의 score 답을 LLM 판정자 셋과 맞댑니다."""
import json, os, re, sys, time, hashlib, statistics as st, urllib.request, concurrent.futures as cf
KEY = os.environ["HEYMOA_EXPERIMENT_KEY"]
J = {}
for n in ("claude-sonnet-5", "gpt-6-sol", "qwen4-max"):
    for l in open(f"sum-judge-{n}.jsonl"):
        r = json.loads(l); k = hashlib.sha1((r["system"] + r["human"]).encode()).hexdigest()
        J.setdefault(k, {"system": r["system"], "human": r["human"]})[n] = r["grade"]
items = [v for v in J.values() if all(isinstance(v.get(n), int) for n in ("claude-sonnet-5", "gpt-6-sol", "qwen4-max"))]
def split(system):
    head, base = system.split("## 이 자리의 등급 기준선", 1)
    crit = [re.sub(r"^- \d: ", "", x) for x in base.strip().split("\n") if re.match(r"^- \d: ", x)]
    return head.strip(), crit[:5], base
def ask(model, it):
    instr, crit, _ = split(it["system"])
    body = {"model": model, "state": {"판정할 것": it["human"]}, "questions": {"g": {"type": "score", "instructions": instr, "criteria": crit}}, "provider": {"data_collection": "deny"}}
    r = urllib.request.Request("https://openrouter.ai/api/alpha/decisions", json.dumps(body).encode(), {"Authorization": "Bearer " + KEY, "Content-Type": "application/json"})
    t = time.time()
    try:
        d = json.load(urllib.request.urlopen(r, timeout=120)); a = d["answers"]["g"]
        p = a["probabilities"]; top = max(p, key=p.get)
        return {"ev": a["score"] + 1, "top": int(top) + 1, "s": time.time() - t, "cost": d.get("usage", {}).get("cost") or 0}
    except urllib.error.HTTPError as e:
        return {"err": f"HTTP{e.code} {e.read().decode()[:120]}"}
    except Exception as e:
        return {"err": repr(e)[:120]}
def agree(a, b):
    n = len(a); ex = sum(x == y for x, y in zip(a, b)) / n; w1 = sum(abs(x - y) <= 1 for x, y in zip(a, b)) / n
    try: rho = st.correlation(a, b, method="ranked")
    except Exception: rho = float("nan")
    return f"n={n:3} exact={ex:.2f} within1={w1:.2f} rho={rho:.2f} mean={st.mean(a):.2f}"
L = ("claude-sonnet-5", "gpt-6-sol", "qwen4-max")
print("단위", len(items))
for n in L:
    others = [round(st.median([it[o] for o in L if o != n] + [it[n]])) for it in items]  # 셋의 중앙값
    print(f"{n:34} vs 셋 중앙값 {agree([it[n] for it in items], others)}")
models = sys.argv[1:]
for m in models:
    with cf.ThreadPoolExecutor(6) as ex: res = list(ex.map(lambda it: ask(m, it), items))
    ok = [(it, r) for it, r in zip(items, res) if "err" not in r]
    errs = [r["err"] for r in res if "err" in r]
    if not ok: print(f"{m:34} 전부 실패: {errs[0]}"); continue
    med = [round(st.median([it[o] for o in L])) for it, _ in ok]
    print(f"{m:34} vs 셋 중앙값 {agree([r['top'] for _, r in ok], med)} 실패={len(errs)} 지연p50={st.median(r['s'] for _, r in ok):.2f}s 비용=${sum(r['cost'] for _, r in ok):.4f}")
    json.dump([{"h": hashlib.sha1(it['human'].encode()).hexdigest(), **r} for it, r in zip(items, res)], open(f"judge-seat-{m.replace('/','_')}.json", "w"))
