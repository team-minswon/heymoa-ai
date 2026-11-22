"""조건별 운영 지표: 실패율·지연(채팅 첫 글자·첫 답·턴 전체 p50/p95)·도구 실패·단가. usage: ops_metrics.py <결과 폴더> <원장>"""
import json, sys, collections, statistics as st
from decimal import Decimal
folder, ledger = sys.argv[1], sys.argv[2]
MODEL = {}
for c, v in json.load(open(f"{folder}/manifest.json"))["call_sites"].items():
    MODEL[c] = {s["model"] for s in v}
cost = collections.Counter()
for l in open(ledger):
    r = json.loads(l)
    if r.get("role", "product") != "product": continue
    for c, ms in MODEL.items():
        if r["model"] in ms and len([1 for x in MODEL.values() if r["model"] in x]) == 1: cost[c] += Decimal(r.get("actual_usd") or r.get("estimated_usd") or 0)
q = lambda xs, p: sorted(xs)[min(len(xs) - 1, int(p * len(xs)))] if xs else float("nan")
R = collections.defaultdict(list)
for l in open(f"{folder}/records.jsonl"):
    r = json.loads(l); R[r["condition"]].append(r)
for c, rs in R.items():
    fail = sum(not r["ok"] for r in rs)
    line = f"{c:28s} 케이스 {len(rs):3d} 실패 {fail} ({fail/len(rs):.0%})"
    if rs[0]["workflow"] == "chat":
        m = [t["metrics"] for r in rs if r["ok"] for t in r["turns"] if t.get("metrics")]
        g = lambda k: [int(x[k]) for x in m if str(x.get(k, "")).isdigit()]
        ft, fa, tt = g("first_token_ms"), g("first_answer_ms"), g("total_ms")
        tools, tf = sum(g("tool_batches")) or 1, sum(g("tool_failures"))
        line += (f" · 첫 글자 p50 {q(ft,.5)/1000:.1f}s p95 {q(ft,.95)/1000:.1f}s · 첫 답 p50 {q(fa,.5)/1000:.1f}s · 턴 p95 {q(tt,.95)/1000:.1f}s"
                 f" · 도구 실패 {sum(g('tool_failures'))}/{sum(g('tools'))} · 수선 {sum(g('repairs'))}")
    else:
        lat = [r["productive_latency_ms"] / 1000 for r in rs if r["ok"] and r.get("productive_latency_ms")]
        line += f" · 회의당 처리 {st.mean(lat):.0f}s" if lat else ""
    if c in cost: line += f" · 케이스당 ${cost[c]/len(rs):.4f}"
    print(line)
