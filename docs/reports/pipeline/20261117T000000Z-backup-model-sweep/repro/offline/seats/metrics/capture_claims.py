"""grade --replay 사본에서 주장 라벨(과제 2) 판정 입력과 답을 jsonl 로 남깁니다. 과금 없음.

usage (heymoa-ai-exp-model-sweep 에서): CAPTURE_OUT=<out> uv run python <this> grade <사본 폴더> --replay ...
"""
import sys, os, json, runpy
sys.path.insert(0, os.getcwd())
from benchmarks.grading.claims import judging as JG
from benchmarks.grading.claims.model_io.rendering import render_label
OUT = os.environ["CAPTURE_OUT"]
orig = JG.label_claim


async def label_claim(model, subject, snapshot=None):
    v = await orig(model, subject, snapshot)
    with open(OUT, "a") as f:
        f.write(json.dumps({"lane": str(subject.lane), "claim": subject.claim, "prompt": render_label(subject, snapshot),
                            "outcome": str(v.outcome), "output": v.output.model_dump(mode="json") if v.output else None},
                           ensure_ascii=False, default=str) + "\n")
    return v
JG.label_claim = label_claim
sys.argv = ["benchmarks", *sys.argv[1:]]
runpy.run_module("benchmarks", run_name="__main__")
