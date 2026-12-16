"""grade --replay 로 (조건, 케이스, 단위, 시스템, 본문, 등급)을 jsonl 로 남깁니다. 과금 없음."""
import sys, os, json, runpy
sys.path.insert(0, os.getcwd())
from benchmarks.grading.execution import records as R
from benchmarks.grading.models import judge as J
OUT = os.environ["CAPTURE_OUT"]
orig = R._grade_one
async def grade_one(judge, row, subject, rubric):
    rec = await orig(judge, row, subject, rubric)
    with open(OUT, "a") as f:
        f.write(json.dumps({"condition": row["condition"], "case_id": row["case_id"], "unit_id": subject.unit_id,
                            "rubric": rubric, "system": getattr(judge, "_system", None),
                            "human": J.render_subject(subject, judge._text) if hasattr(judge, "_text") else None,
                            "grade": rec.grade}, ensure_ascii=False, default=str) + "\n")
    return rec
R._grade_one = grade_one
sys.argv = ["benchmarks", *sys.argv[1:]]
runpy.run_module("benchmarks", run_name="__main__")
