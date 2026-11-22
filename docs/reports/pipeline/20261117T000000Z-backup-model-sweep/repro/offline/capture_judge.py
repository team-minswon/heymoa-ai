"""grade --replay 를 돌리며 판정자에게 간 (단위, 시스템, 본문)을 jsonl 로 남깁니다. 과금 없음."""
import sys, os, json, runpy
sys.path.insert(0, os.getcwd())
from benchmarks.grading.models import judge as J
OUT = os.environ["CAPTURE_OUT"]
orig = J.Judge.grade
async def grade(self, subject):
    out = await orig(self, subject)
    with open(OUT, "a") as f:
        f.write(json.dumps({"unit_id": subject.unit_id, "system": self._system,
                            "human": J.render_subject(subject, self._text),
                            "grade": getattr(out, "grade", None)}, ensure_ascii=False, default=str) + "\n")
    return out
J.Judge.grade = grade
sys.argv = ["benchmarks", *sys.argv[1:]]
runpy.run_module("benchmarks", run_name="__main__")
