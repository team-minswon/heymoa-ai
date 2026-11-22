"""근거 발화(±1줄)를 붙여 같은 두 물음을 다시 묻습니다. 결정 모델과 LLM 대조군을 같은 입력으로."""
import json, os, sys, glob, statistics as st, urllib.request, concurrent.futures as cf
import links_seat as L
U = {}
for f in glob.glob(os.path.expanduser("~/heymoa-experiments/cross-meeting-links/series/*.json")):
    for m in json.load(open(f))["meetings"]:
        U[m["id"]] = {u[0]: f"[{u[0]}] {u[1]}: {u[2]}" for u in m["utterances"]}
def lines(meeting, ids):
    u = U.get(meeting, {}); keep = sorted({i + d for i in ids for d in (-1, 0, 1) if i + d in u})
    return "\n".join(u[i] for i in keep)
def state(r):
    return {"앞선 회의 항목": f"[{r['past_kind']}] {r['past_text']}\n근거 발화:\n{lines(r['past_meeting'], r['past_evidence'])}",
            "현재 회의 명제": f"[{r['kind']}] {r['text']}\n근거 발화:\n{lines(r['meeting'], r['evidence'])}"}
missing = sum(1 for r in L.rows if r["meeting"] not in U or r["past_meeting"] not in U)
print("전사를 못 찾은 연결", missing)
def ask_dec(m, r):
    q = {"same": {"type": "noul", "instructions": L.SAME, "criteria": {"true": "같은 구체 사안 하나다", "false": "같은 주제의 다른 대상이거나 다른 속성·작업·기간이다"}},
         "rel": {"type": "noul", "instructions": L.REL[r["fate"]], "criteria": {"true": f"「{r['fate']}」 관계가 근거 발화로 성립한다", "false": "성립하지 않거나 근거가 없다"}}}
    body = {"model": m, "state": state(r), "questions": q, "provider": {"data_collection": "deny"}}
    url = "https://openrouter.ai/api/alpha/decisions"
    try:
        d = json.load(urllib.request.urlopen(urllib.request.Request(url, json.dumps(body).encode(), {"Authorization": "Bearer " + L.KEY, "Content-Type": "application/json"}), timeout=60))
        a = d["answers"]; return {"same": a["same"]["noul"], "rel": a["rel"]["noul"], "cost": d.get("usage", {}).get("cost") or 0}
    except Exception as e: return {"err": repr(e)[:100]}
def ask_llm(m, r):
    s = state(r)
    prompt = (f"앞선 회의 항목: {s['앞선 회의 항목']}\n\n현재 회의 명제: {s['현재 회의 명제']}\n\n물음 same: {L.SAME}\n물음 rel: {L.REL[r['fate']]}\n\n"
              "근거 발화로 판단하세요. 각 물음이 참일 확률(0~1)을 JSON {\"same\":..,\"rel\":..} 로만 답하세요.")
    body = {"model": m, "messages": [{"role": "user", "content": prompt}], "response_format": {"type": "json_object"},
            "reasoning": {"effort": "minimal" if "luna" in m else "low"}, "provider": {"only": ["openai", "azure"]}}
    try:
        d = json.load(urllib.request.urlopen(urllib.request.Request("https://openrouter.ai/api/v1/chat/completions", json.dumps(body).encode(), {"Authorization": "Bearer " + L.KEY, "Content-Type": "application/json"}), timeout=90))
        a = json.loads(d["choices"][0]["message"]["content"]); return {"same": float(a["same"]), "rel": float(a["rel"]), "cost": d.get("usage", {}).get("cost") or 0}
    except Exception as e: return {"err": repr(e)[:100]}
for m in sys.argv[1:]:
    f = ask_llm if m.startswith("openai/gpt-6-luna") and "decisions" not in m or m == "openai/gpt-6-sol" else ask_dec
    with cf.ThreadPoolExecutor(8) as ex: res = list(ex.map(lambda r: f(m, r), L.rows))
    ok = [(g, x) for g, x in zip(L.good, res) if "err" not in x]
    if not ok: print(m, "실패", res[0]); continue
    s = lambda x: min(x["same"], x["rel"]); kept = [g for g, x in ok if s(x) >= 0.5]
    json.dump(res, open(f"links-ev-{m.replace('/','_')}.json", "w"))
    print(f"{m:32} AUC={L.auc([s(x) for g,x in ok if g],[s(x) for g,x in ok if not g]):.2f}  same만 AUC={L.auc([x['same'] for g,x in ok if g],[x['same'] for g,x in ok if not g]):.2f}  0.5로 남는 {len(kept)}/{len(ok)} 중 틀림 {kept.count(False)/max(1,len(kept)):.0%} · 맞는데 버림 {sum(1 for g,x in ok if g and s(x)<0.5)} 실패={len(res)-len(ok)} 비용=${sum(x['cost'] for _,x in ok):.3f}")
