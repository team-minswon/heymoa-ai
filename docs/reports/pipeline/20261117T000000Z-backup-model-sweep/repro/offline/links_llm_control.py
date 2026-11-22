"""같은 입력(근거 발화 없음)으로 LLM 에게 같은 두 물음을 확률로 묻는 대조군."""
import json, os, sys, statistics as st, urllib.request, concurrent.futures as cf
from links_seat import rows, good, SAME, REL, auc, KEY
def ask(m, r):
    prompt = (f"앞선 회의 항목: [{r['past_kind']}] {r['past_text']}\n현재 회의 명제: [{r['kind']}] {r['text']}\n\n"
              f"물음 same: {SAME}\n물음 rel: {REL[r['fate']]}\n\n각 물음이 참일 확률(0~1)을 JSON {{\"same\":..,\"rel\":..}} 로만 답하세요.")
    body = {"model": m, "messages": [{"role": "user", "content": prompt}], "response_format": {"type": "json_object"},
            "reasoning": {"effort": "minimal" if "luna" in m else "low"}, "provider": {"only": ["openai", "azure"]}}
    req = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions", json.dumps(body).encode(), {"Authorization": "Bearer " + KEY, "Content-Type": "application/json"})
    try:
        d = json.load(urllib.request.urlopen(req, timeout=90)); a = json.loads(d["choices"][0]["message"]["content"])
        return {"same": float(a["same"]), "rel": float(a["rel"]), "cost": d.get("usage", {}).get("cost") or 0}
    except Exception as e:
        return {"err": repr(e)[:100]}
for m in sys.argv[1:]:
    with cf.ThreadPoolExecutor(8) as ex: res = list(ex.map(lambda r: ask(m, r), rows))
    ok = [(g, x) for g, x in zip(good, res) if "err" not in x]
    s = lambda x: min(x["same"], x["rel"])
    kept = [g for g, x in ok if s(x) >= 0.5]
    print(f"{m:32} AUC={auc([s(x) for g,x in ok if g],[s(x) for g,x in ok if not g]):.2f}  0.5로 거르면 남는 {len(kept)}/{len(ok)} 중 틀림 {kept.count(False)/max(1,len(kept)):.0%} · 맞는데 버림 {sum(1 for g,x in ok if g and s(x)<0.5)} 실패={len(res)-len(ok)} 비용=${sum(x['cost'] for _,x in ok):.3f}")
