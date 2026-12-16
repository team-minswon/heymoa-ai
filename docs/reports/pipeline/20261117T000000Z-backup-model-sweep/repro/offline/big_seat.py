"""채점 판정자 자리 큰 표본: 이전 벤치마크의 두 LLM 판정 위에서 결정 모델 기대 점수를 잽니다.

usage: big_seat.py ask <model>...   → cap/dec-<model>.jsonl 에 이어 씀(이미 있는 단위는 건너뜀)
       big_seat.py report
"""
import json, os, sys, time, glob, statistics as st, urllib.request, concurrent.futures as cf, re, itertools
from judge_seat2 import baselines, auc
HERE = os.path.dirname(os.path.abspath(__file__)); CAP = os.path.join(HERE, "cap")
FR = "/home/min/Projects/HeyMoa/fr-results"
SETS = {  # 캡처 폴더 → (lane, 다른 판정자 폴더)
    "e072-fr-sum-ops2-ko-meeting-gold-holdout-23-2026-11-08-meeting_summary": "요약 ko ops2",
    "e073-fr-sum-ami-ko-meeting-gold-10-2026-11-08-meeting_summary": "요약 ko ami",
    "e076-fr-sum-wasm-en-meeting-gold-50-2026-11-09-meeting_summary": "요약 en wasm",
    "e041-fr-chat-ko-deployed-pool-r1-2026-11-06-chat": "채팅 ko",
    "e021-fr-live-ko-base-holdout-13-r2-2026-11-02-live": "실시간 ko",
}

def units():
    out = []
    for base, lane in SETS.items():
        other = {(g["condition"], g["case_id"], g["unit_id"]): g["grade"] for g in map(json.loads, open(f"{FR}/{base}/grades.jsonl"))}
        judge = json.load(open(f"{FR}/{base}/grading.json"))["judge_model"].split("/")[-1]
        for r in map(json.loads, open(f"{CAP}/{base}-sonnet.jsonl")):
            o = other.get((r["condition"], r["case_id"], r["unit_id"]))
            if isinstance(r["grade"], int) and isinstance(o, int):
                out.append({"lane": lane, "key": f"{base}|{r['condition']}|{r['case_id']}|{r['unit_id']}", "sonnet": r["grade"], "other": o, "other_judge": judge, "system": r["system"], "human": r["human"]})
    return out

def ask(model, u):
    instr = re.split(r"## (?:등급의 뜻|What the grades mean)", u["system"])[0].strip()
    body = {"model": model, "state": {"판정할 것": u["human"]}, "questions": {"g": {"type": "score", "instructions": instr, "criteria": baselines(u["system"])}}, "provider": {"data_collection": "deny"}}
    req = urllib.request.Request("https://openrouter.ai/api/alpha/decisions", json.dumps(body).encode(), {"Authorization": "Bearer " + os.environ["HEYMOA_EXPERIMENT_KEY"], "Content-Type": "application/json"})
    for attempt in range(3):
        t = time.time()
        try:
            d = json.load(urllib.request.urlopen(req, timeout=120))
            return {"key": u["key"], "ev": d["answers"]["g"]["score"] + 1, "p": d["answers"]["g"]["probabilities"], "s": time.time() - t, "cost": d.get("usage", {}).get("cost") or 0}
        except urllib.error.HTTPError as e:
            err = f"HTTP{e.code} {e.read().decode()[:160]}"
            if e.code not in (429, 500, 502, 503): break
        except Exception as e:
            err = repr(e)[:160]
        time.sleep(2 * (attempt + 1))
    return {"key": u["key"], "err": err}

def run(model, us):
    path = f"{CAP}/dec-{model.replace('/', '_')}.jsonl"
    done = {json.loads(l)["key"] for l in open(path)} if os.path.exists(path) else set()
    todo = [u for u in us if u["key"] not in done]
    with open(path, "a") as f, cf.ThreadPoolExecutor(6) as ex:
        for r in ex.map(lambda u: ask(model, u), todo):
            f.write(json.dumps(r) + "\n"); f.flush()
    rs = [json.loads(l) for l in open(path)]
    print(f"{model}: {len(rs)} 단위 실패 {sum('err' in r for r in rs)} ${sum(r.get('cost', 0) for r in rs):.3f}", flush=True)

def rho(a, b):
    return st.correlation(a, b, method="ranked")

def report():
    us = units(); D = {}
    for p in glob.glob(f"{CAP}/dec-*.jsonl"):
        D[os.path.basename(p)[4:-6]] = {r["key"]: r["ev"] for r in map(json.loads, open(p)) if "ev" in r}
    names = sorted(D)
    for lane in [*dict.fromkeys(u["lane"] for u in us), "전체"]:
        L = [u for u in us if lane in ("전체", u["lane"])]
        oj = L[0]["other_judge"] if lane != "전체" else "sol·flash"
        s = [u["sonnet"] for u in L]; o = [u["other"] for u in L]; m = [(a + b) / 2 for a, b in zip(s, o)]
        print(f"\n## {lane}  n={len(L)}  sonnet 평균 {st.mean(s):.2f} · {oj} 평균 {st.mean(o):.2f}  5점 비율(둘 평균=5) {sum(x == 5 for x in m) / len(m):.2f}")
        print(f"  LLM 끼리      sonnet↔{oj} rho={rho(s, o):.2f}  sonnet→{oj}5 auc={auc(s, [x == 5 for x in o]):.2f}  {oj}→sonnet5 auc={auc(o, [x == 5 for x in s]):.2f}")
        rows = []
        for n in names + ["앙상블"]:
            get = (lambda k: st.mean(D[x][k] for x in names) if all(k in D[x] for x in names) else None) if n == "앙상블" else D[n].get
            K = [(u, get(u["key"])) for u in L if get(u["key"]) is not None]
            if len(K) < 10: continue
            ev = [v for _, v in K]; ss = [u["sonnet"] for u, _ in K]; oo = [u["other"] for u, _ in K]; mm = [(a + b) / 2 for a, b in zip(ss, oo)]
            rows.append((rho(ev, mm), n, f"  {n:30} n={len(K):4} ↔sonnet {rho(ev, ss):.2f} ↔{oj} {rho(ev, oo):.2f} ↔평균 {rho(ev, mm):.2f}  auc5 {auc(ev, [x == 5 for x in mm]):.2f}  auc≤2 {auc([-e for e in ev], [x <= 2 for x in mm]):.2f}"))
        for _, _, line in sorted(rows, reverse=True): print(line)

if __name__ == "__main__":
    if sys.argv[1] == "report": report()
    else:
        us = units(); print("단위", len(us), flush=True)
        with cf.ThreadPoolExecutor(2) as ex: list(ex.map(lambda m: run(m, us), sys.argv[2:]))
