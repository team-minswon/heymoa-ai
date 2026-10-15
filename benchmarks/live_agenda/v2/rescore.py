"""끝난 lean 회차를 호출 없이 다시 채점합니다. 자가 바뀌었을 때 옛 회차도 같은 자로 맞대려는 것입니다.

    uv run python -m benchmarks.live_agenda.v2.rescore <회차 폴더> [<회차 폴더> ...]

`preds.pkl` 과 `traces.jsonl` 을 읽어 `lean.md` 를 다시 씁니다. 관계 간선이 있는 회차면 관계 판정도 붙입니다(판정은 캐시).
"""

import asyncio
import json
import pickle
import sys
from pathlib import Path

from benchmarks.live_agenda.assign import Promotion
from benchmarks.live_agenda.run import build_cases
from benchmarks.live_agenda.v2.lean import _report
from benchmarks.live_agenda.v2.link_eval import relation_lines
from benchmarks.live_agenda.v2.models import TRACES, Codex
from benchmarks.live_agenda.v2.prompts import use_modules
from benchmarks.live_agenda.v2.readable import write_readable


async def _rescore(run: Path) -> None:
    got = pickle.loads((run / "preds.pkl").read_bytes())  # noqa: S301 - 우리가 쓴 회차 파일
    modules = next((g["modules"] for g in got.values() if g.get("modules")), None)
    if modules:
        use_modules(modules)
    TRACES[:] = [json.loads(x) for x in (run / "traces.jsonl").read_text("utf-8").splitlines()]
    cases = {
        m: (lines, [i for i in items if i.kind != "AGENDA"])
        for m, (lines, _, items) in build_cases(list(got)).items()
    }
    text = _report(run.name, Promotion(), cases, got)
    if any(getattr(st, "edges", ()) for g in got.values() for _, _, st in g.get("periodic", [])):
        text += await relation_lines(cases, got, asyncio.Semaphore(3), Codex("sol"))
    (run / "lean.md").write_text(text, "utf-8")
    await write_readable(run, cases, got, asyncio.Semaphore(3), Codex("sol"))
    print(run / "lean.md")


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        asyncio.run(_rescore(Path(arg)))
