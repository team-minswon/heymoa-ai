"""캡처한 주장 라벨(gemini-2.5-flash) → claims-items.json. 채팅 조건 8개 층화 표본 + 요약 소표본."""
import json, random, collections
from pathlib import Path

CAP = Path(__file__).parent / "cap"
R = "/home/min/Projects/HeyMoa/model-sweep/results/"
BAD = {"근거 없음", "전사와 모순"}
rng = random.Random(7)
MAXLEN = 30000  # mammoth 16k 토큰 한도


def load(cap, folder):
    cond = collections.defaultdict(set)
    for l in open(R + folder + "/claims.jsonl"):
        r = json.loads(l)
        if r["task"] == "label" and r["claim"]: cond[r["claim"]].add(r["condition"])
    out = []
    for l in open(CAP / cap):
        r = json.loads(l)
        o = r["output"]
        if not o or o.get("status") != "판정함" or len(r["prompt"]) > MAXLEN: continue
        cs = cond.get(r["claim"], set())
        if len(cs) != 1: continue
        out.append({"cond": next(iter(cs)), "claim": r["claim"], "prompt": r["prompt"], "flash": o["label"], "bad": o["label"] in BAD})
    return list({x["prompt"]: x for x in out}.values())


items = []
chat = load("claims-chat.jsonl", "e008-ms-chat-pool-2026-11-17-chat-gpt-6-sol")
for c in sorted({x["cond"] for x in chat}):
    pool = [x for x in chat if x["cond"] == c]
    for s, cap in ((True, 25), (False, 45)):
        st = [x for x in pool if x["bad"] == s]; take = rng.sample(st, min(cap, len(st)))
        items += [dict(x, lane="chat", w=len(st) / len(take)) for x in take]
summ = load("claims-sum.jsonl", "e001-ms-pilot-sum-2026-11-17-meeting_summary-claude-sonnet-5")
bad = [x for x in summ if x["bad"]]; ok = rng.sample([x for x in summ if not x["bad"]], 60 - len(bad))
items += [dict(x, lane="summary", w=1.0) for x in bad] + [dict(x, lane="summary", w=(len(summ) - len(bad)) / len(ok)) for x in ok]
for i, x in enumerate(items): x["id"] = f"a{i}"
json.dump(items, open(CAP / "claims-items.json", "w"), ensure_ascii=False)
print(len(items), collections.Counter((x["lane"], x["cond"], x["bad"]) for x in items))
