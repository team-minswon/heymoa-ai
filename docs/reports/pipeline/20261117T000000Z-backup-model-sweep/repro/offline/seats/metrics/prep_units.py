"""units-cap.jsonl → faith-items.json · cover-items.json (표본·가중치 포함). uv 로 돌립니다(pyarrow).

usage (heymoa-ai-exp-model-sweep 에서): uv run python <this>
"""
import json, random, re, collections, sys, os
from pathlib import Path
sys.path.insert(0, os.getcwd())
from benchmarks.grading.units.gold import load_gold

HERE = Path(__file__).parent; CAP = HERE / "cap"
DS = Path("/home/min/Projects/HeyMoa/fr-datasets")
CONDS = [("e006", "luna"), ("e006", "luna-pro"), ("e007", "qwen38f-noreason"), ("e013", "dsv41f-noreason"),
         ("e018", "sol-noreason"), ("e018", "glm53-minimal-biglimit"), ("e005", "jev-114"), ("e009", "reflex")]
WRONG = {"distorted", "fabricated"}
rows = [json.loads(l) for l in open(CAP / "units-cap.jsonl")]
rows = [r for r in rows if (r["folder"][:4], r["condition"]) in CONDS]
rng = random.Random(7)

# ── faith ──
faith = collections.defaultdict(dict)  # (cond, case, label-chunk-text) → item
for r in rows:
    if r["kind"] != "faith": continue
    blocks = re.split(r"\n\n(?=R\d+ \()", r["human"].removeprefix("ITEMS:\n"))
    ans = {a["r"]: a["verdict"] for a in (r["answer"] or {}).get("faiths", [])}
    for b in blocks:
        lab = b.split(" ", 1)[0]
        head, ev = b.split("\nevidence:\n", 1)
        key = (r["folder"][:4], r["condition"], r["case_id"], head)
        it = faith[key] if key in faith else faith.setdefault(key, {"cond": r["condition"], "case": r["case_id"],
                                                                 "item": head.split(" ", 1)[1], "evidence": ev})
        it[r["family"]] = ans.get(lab)
fi = [dict(v, id=f"f{i}") for i, v in enumerate(faith.values()) if v.get("sol") and v.get("sonnet")]
out = []
for _, c in CONDS:
    pool = [x for x in fi if x["cond"] == c]
    strata = {"BW": [x for x in pool if x["sol"] in WRONG and x["sonnet"] in WRONG],
              "OW": [x for x in pool if (x["sol"] in WRONG) != (x["sonnet"] in WRONG)],
              "F": [x for x in pool if x["sol"] not in WRONG and x["sonnet"] not in WRONG]}
    for s, cap in (("BW", 20), ("OW", 15), ("F", 40)):
        take = rng.sample(strata[s], min(cap, len(strata[s])))
        for x in take: out.append(dict(x, stratum=s, w=len(strata[s]) / len(take)))
json.dump(out, open(CAP / "faith-items.json", "w"), ensure_ascii=False)
print("faith", len(out), collections.Counter((x["cond"], x["stratum"]) for x in out))

# ── cover ──
gold = load_gold("ops2-ko-live-gold-holdout-23", DS).by_meeting
cov = []
for r in rows:
    if r["kind"] != "cover" or not r["answer"]: continue
    rec, units = r["human"].split("\n\nUNITS:\n", 1)
    us = [u.split(" ", 1)[1] for u in units.split("\n")]
    mine = [g for g in gold[r["case_id"]] if g.source.value != r["family"]]
    assert len(mine) == len(us), (len(mine), len(us))
    ans = {a["u"]: a for a in r["answer"]["covers"]}
    for n, (u, g) in enumerate(zip(us, mine), 1):
        a = ans.get(f"U{n}")
        if a: cov.append({"cond": r["condition"], "case": r["case_id"], "judge": r["family"], "record": rec.removeprefix("RECORD:\n"),
                          "unit": u, "llm": a["verdict"], "core": g.is_core, "agreed": g.agreed})
# 회의 4개를 모든 조건에 공통으로
common = set.intersection(*({x["case"] for x in cov if x["cond"] == c} for _, c in CONDS))
cases = sorted(common); rng.shuffle(cases); pick = set(cases[:4])
co = [dict(x, id=f"c{i}") for i, x in enumerate(cov) if x["case"] in pick]
json.dump(co, open(CAP / "cover-items.json", "w"), ensure_ascii=False)
print("cover", len(co), "meetings", sorted(pick), collections.Counter(x["llm"] for x in co))
