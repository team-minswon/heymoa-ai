"""관계 자리(live/relate_inline) 입력을 운영 회의 23개의 명제로 만들고 luna(none)·sol(none) 답을 받습니다.

후보: 명제마다 마지막 근거가 앞선 명제 중 60 줄 안의 가까운 셋(제품 `near_sequences` 60), 그 쌍에 relations.yml 규칙이
허용하는 종류·방향을 모두 후보 행으로 둡니다(제품의 의미 검색 축은 뺐습니다). 한 호출에 행 30개까지(`max_candidates`).
렌더는 제품 `render_relate_request` 와 같습니다.

usage: relation_llm.py → cap/relation-llm.json
"""
import json, re, sys, yaml
from common import CAP, Store, responses, call_responses, pmap, prompt

RULES = yaml.safe_load(open("/home/min/Projects/HeyMoa/heymoa-ai-exp-model-sweep/src/heymoa/infrastructure/policies/relations.yml"))["relations"]
CHECKS = {
    "supports": "s가 t의 실제 목표 필요·선택 이점·사실성 근거를 제공하나요?",
    "challenges": "s가 t 자체의 주장·선택안의 실제 반례·위험인가요?",
    "explains": "s가 t에서 실제 발생한 현상의 원인인가요?",
    "addresses": "s가 t의 실제 질문·문제에 답하거나 대응하나요?",
    "implements": "s의 직접 작업이 t에서 정한 내용의 실제 일부를 수행하나요?",
    "details": "구체적인 s가 포괄적인 t의 같은 범위에 새 값·조건·방법을 더하나요?",
    "updates": "s가 바로 그 t의 현재까지 실제 진행·결과·실패·미착수를 보고하나요?",
}
NEAR, PARTNERS, MAX_ROWS = 60, 3, 30
FMT = {"type": "json_schema", "name": "RelateOutput", "schema": {
    "type": "object", "additionalProperties": False, "required": ["checks"],
    "properties": {"checks": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["number", "basis", "verdict"],
                                                        "properties": {"number": {"type": "string"}, "basis": {"type": "string"},
                                                                       "verdict": {"type": "string", "enum": ["VALID", "INVALID", "INSUFFICIENT"]}}}}}}}


def accepts(rule, s, t):
    return s in rule["sources"] and t in rule["targets"] and (not rule.get("same_kind_only") or s == t)


def rows_of(props):
    """(new idx, partner idx) 쌍마다 허용 (field, s, t) 목록."""
    pairs = []
    for i, p in enumerate(props):
        near = [j for j in range(i - 1, -1, -1) if p["ev"][-1] - props[j]["ev"][-1] <= NEAR][:PARTNERS]
        for j in near:
            cand = [(r["field"], s, t) for r in RULES.values() for s, t in ((i, j), (j, i)) if accepts(r, props[s]["kind"], props[t]["kind"])]
            if cand: pairs.append({"new": i, "partner": j, "rows": cand})
    return pairs


def render(props, rows):
    shown = sorted({x for _, s, t in rows for x in (s, t)}, key=lambda k: props[k]["ev"][-1])
    label = {k: f"P{n}" for n, k in enumerate(shown, 1)}
    quotes = {q: f"Q{n}" for n, q in enumerate(dict.fromkeys(props[k]["quote"] for k in shown), 1)}
    P = {k: {"id": label[k], "kind": props[k]["kind"], "content": props[k]["content"], "quote": quotes[props[k]["quote"]]} for k in shown}
    grouped = {}
    for n, (f, s, t) in enumerate(rows, 1):
        grouped.setdefault(f, []).append({"number": str(n), "field": f, "s": P[s], "t": P[t], "check": CHECKS[f]})
    return json.dumps({"quotes": {r: q for q, r in quotes.items()}, "candidates": [x for v in grouped.values() for x in v]},
                      ensure_ascii=False, separators=(",", ":"))


def main():
    D = json.load(open(f"{CAP}/agenda-inputs.json"))
    system = re.split(r"\{\{\s*input\s*\}\}", prompt("live/relate_inline"))[0].rstrip()
    calls = []
    for m in D["meetings"]:
        props = [dict(p, quote=re.sub(r"^\[[^\]]+\] ", "", p["ev_text"])) for p in m["props"]]
        chunk = []
        for pr in rows_of(props):
            if sum(len(x["rows"]) for x in chunk) + len(pr["rows"]) > MAX_ROWS and chunk:
                calls.append((m["meeting"], props, chunk)); chunk = []
            chunk.append(pr)
        if chunk: calls.append((m["meeting"], props, chunk))
    print("호출", len(calls), "쌍", sum(len(c) for _, _, c in calls), "행", sum(len(x["rows"]) for _, _, c in calls for x in c), flush=True)
    if sys.argv[1:] == ["count"]: return
    luna, sol = Store("relation-luna"), Store("relation-sol")
    out = []
    jobs = []
    for mid, props, chunk in calls:
        rows = [r for x in chunk for r in x["rows"]]
        jobs.append((mid, props, chunk, rows, render(props, rows)))

    def run(j, model, store):
        return store.get_or(responses(model, "none", system, j[4], FMT), call_responses)
    L = pmap(lambda j: run(j, "openai/gpt-6-luna", luna), jobs)
    S = pmap(lambda j: run(j, "openai/gpt-6-sol", sol), jobs)
    for (mid, props, chunk, rows, user), l, s in zip(jobs, L, S):
        def verdicts(r):
            if not r.get("parsed"): return None
            return {c["number"]: c["verdict"] for c in r["parsed"]["checks"]}
        lv, sv = verdicts(l), verdicts(s)
        n = 0
        for x in chunk:
            x_rows = []
            for f, a, b in x["rows"]:
                n += 1
                x_rows.append({"field": f, "s": a, "t": b, "luna": lv and lv.get(str(n)), "sol": sv and sv.get(str(n))})
            out.append({"meeting": mid, "p_new": props[x["new"]], "p_partner": props[x["partner"]], "new": x["new"], "partner": x["partner"], "rows": x_rows})
        out[-1].setdefault("_call", {"luna_s": l.get("s"), "sol_s": s.get("s")})
    json.dump(out, open(f"{CAP}/relation-llm.json", "w"), ensure_ascii=False)
    print("luna 실패", sum(not l.get("parsed") for l in L), "sol 실패", sum(not s.get("parsed") for s in S),
          f"luna ${sum(l.get('cost', 0) for l in L):.3f} sol ${sum(s.get('cost', 0) for s in S):.3f}")


if __name__ == "__main__":
    main()
