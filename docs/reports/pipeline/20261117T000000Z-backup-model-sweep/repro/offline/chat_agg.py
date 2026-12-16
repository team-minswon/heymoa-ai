"""채팅 채점 폴더 쌍(sol·qwen)을 조건별 평균 등급·근거 없는 주장 비율로 묶습니다. usage: chat_agg.py <원 폴더>..."""
import json, sys, collections
for base in sys.argv[1:]:
    g = {j: collections.defaultdict(list) for j in ("gpt-6-sol", "qwen4-max")}
    for j in g:
        for l in open(f"{base}-{j}/grades.jsonl"):
            r = json.loads(l)
            if r.get("grade") is not None: g[j][r["condition"]].append(r["grade"])
    cl = collections.defaultdict(collections.Counter)
    for l in open(f"{base}-gpt-6-sol/claims.jsonl"):
        r = json.loads(l)
        if r.get("claim") is None or r.get("outcome") != "판정함": continue
        cl[r["condition"]][r["output"]["label"]] += 1
    print(base.split("/")[-1])
    for c in sorted(g["gpt-6-sol"], key=lambda c: -sum(g["gpt-6-sol"][c]) / len(g["gpt-6-sol"][c])):
        s, q = g["gpt-6-sol"][c], g["qwen4-max"].get(c, [])
        print(f"  {c:28s} sol {sum(s)/len(s):.2f} (n={len(s)}, 3이하 {sum(x<=3 for x in s)})  qwen {sum(q)/max(len(q),1):.2f}  주장 {sum(cl[c].values())} 뒷받침 {cl[c]["인용이 뒷받침함"]/max(sum(cl[c].values()),1):.0%} {dict(cl[c].most_common(4))}")
