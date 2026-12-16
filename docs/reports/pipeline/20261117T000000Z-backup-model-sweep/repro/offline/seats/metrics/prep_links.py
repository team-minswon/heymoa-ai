"""회의 간 연결 판정 등급 자리: 회차 links.jsonl 의 Sonnet(v3) 등급과 판정자가 본 연결 블록을 links-items.json 으로.

usage (heymoa-ai-exp-model-sweep 에서): uv run python <this>
"""
import json, random, collections, sys, os
from pathlib import Path
sys.path.insert(0, os.getcwd())
from benchmarks.meeting_links.data import EXPERIMENT_HOME, load_all
from benchmarks.meeting_links import judge as JD
from benchmarks.meeting_links.verdict import _wrong

OUT = Path(__file__).parent / "cap" / "links-items.json"
meetings = {m.inputs.meeting_id: m for s in load_all() for m in s.meetings}
rng = random.Random(7)
items = {}
for run in sorted((EXPERIMENT_HOME / "runs").glob("*")):
    if "smoke" in run.name or not (run / "links.jsonl").exists(): continue
    tag = run.name.split("-", 2)[2].rsplit("-", 1)[0]  # lk-base-t1 → lk-base
    for r in map(json.loads, (run / "links.jsonl").read_text().splitlines()):
        if "error" in r or "grade" not in r or r["meeting"] not in meetings or r["past_meeting"] not in meetings: continue
        ev = JD._evidence(meetings[r["meeting"]], json.loads(r["evidence"]) if isinstance(r["evidence"], str) else r["evidence"])
        pev = JD._evidence(meetings[r["past_meeting"]], json.loads(r["past_evidence"]) if isinstance(r["past_evidence"], str) else r["past_evidence"])
        block = "\n".join([f"L1 연결: 이번 항목이 지난 항목을 「{r['fate']}」",
                           f"  이번 회의 항목 ({r['kind']}) {r['text']}", *[f"    {s}" for s in ev],
                           f"  지난 회의 항목 ({r['past_kind']}, {r['past_date']}) {r['past_text']}", *[f"    {s}" for s in pev]])
        items[(tag, r["key"])] = {"cond": tag, "key": r["key"], "fate": r["fate"], "block": block, "kind": r["kind"],
                                  "row": {k: v for k, v in r.items() if k not in ("answers", "reason", "grade", "correct", "same_work")},
                                  "old": {"grade": r["grade"], "correct": r["correct"], "same_work": r["same_work"], "wrong3": _wrong(r)}}
by = collections.defaultdict(list)
for it in items.values(): by[it["cond"]].append(it)
out = []
for c, xs in sorted(by.items()):
    take = rng.sample(xs, min(90, len(xs)))
    out += [dict(x, id=f"l{len(out) + i}", w=len(xs) / len(take)) for i, x in enumerate(take)]
json.dump({"prompt": JD._PROMPT, "items": out}, open(OUT, "w"), ensure_ascii=False)
print(len(out), {c: (len(xs), sum(x["old"]["wrong3"] for x in xs)) for c, xs in by.items()})
print(out[0]["block"])
