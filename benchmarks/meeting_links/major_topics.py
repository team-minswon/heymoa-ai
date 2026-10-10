"""대주제 배정 시제품입니다. 회의가 끝날 때마다 한 호출로 그 회의 안건을 기존 대주제나 새 대주제에 넣고,
Sonnet·sol 이 각자 안건마다 가장 맞는 대주제를 골라 합의한 것과 맞댑니다.

    MEETING_LINKS_SECTIONS_DIR=~/heymoa-experiments/live-agenda/sections \\
      uv run python -m benchmarks.meeting_links.major_topics --tag mt-small --series ops:A,ami:B
"""

import argparse
import asyncio
import json
import time
from collections import Counter
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from benchmarks.meeting_links.codex import CodexRegistry
from benchmarks.meeting_links.data import EXPERIMENT_HOME, load_all
from benchmarks.meeting_links.judge import ask_sonnet
from benchmarks.meeting_links.linking import _PROMPTS

_PROMPT = (_PROMPTS / "major-topics.md").read_text("utf-8")
_MEMBERS = 4
_NEW = "새"
_JUDGE = """프로젝트 회의의 안건을 대주제 아래로 모은 결과를 채점합니다. 대주제는 프로젝트 지도의 맨 위 묶음이고 여러 회의의 안건을 함께 부릅니다.
안건마다 아래 대주제 목록에서 그 안건이 다루는 일이 가장 잘 드는 대주제 하나를 고릅니다. 어느 것에도 들지 않으면 없음을 고릅니다. 주어진 내용에 없는 사실로 판단하지 않습니다."""


def _section(meeting: Any, index: int, texts: dict[str, str]) -> str:
    section = meeting.sections[index]
    items = "; ".join(texts[m][:80] for m in section.members[:_MEMBERS] if m in texts)
    return f"「{section.title}」 항목: {items}"


async def _structured(model: Any, system: str, human: str, name: str, schema: dict[str, Any]) -> Any:
    runnable = model.with_structured_output({"name": name, "schema": schema}, method="json_schema")
    for attempt in range(3):
        try:
            return await runnable.ainvoke([SystemMessage(system), HumanMessage(human)])
        except Exception:  # noqa: BLE001 - 그 회의만 다시 시도합니다
            await asyncio.sleep(10 * (attempt + 1))
    return None


async def _assign(model: Any, series: Any, texts: dict[str, str], holdout: set[str]) -> dict[str, Any]:
    majors: list[dict[str, str]] = []
    placed: list[dict[str, Any]] = []
    seconds: list[float] = []
    for meeting in series.meetings:
        if meeting.inputs.meeting_id in holdout or not meeting.sections:
            continue
        labels = [f"S{i}" for i in range(1, len(meeting.sections) + 1)]
        lines = ["지금까지의 대주제:"] + [f"M{j} {m['title']} — {m['desc']}" for j, m in enumerate(majors, start=1)]
        lines += ["", f"이번 회의 안건({meeting.date}):"]
        lines += [f"{lab} {_section(meeting, i, texts)}" for i, lab in enumerate(labels)]
        item = {
            "type": "object",
            "properties": {
                "s": {"type": "string", "enum": labels},
                "reason": {"type": "string"},
                "major": {"type": "string", "enum": [*(f"M{j}" for j in range(1, len(majors) + 1)), _NEW]},
                "new_title": {"type": "string"},
                "new_desc": {"type": "string"},
            },
            "required": ["s", "reason", "major", "new_title", "new_desc"],
            "additionalProperties": False,
        }
        schema = {"type": "object", "properties": {"items": {"type": "array", "items": item}}, "required": ["items"], "additionalProperties": False}
        started = time.monotonic()
        raw = await _structured(model, _PROMPT, "\n".join(lines), "MajorTopics", schema) or {"items": []}
        seconds.append(time.monotonic() - started)
        created: dict[str, int] = {}
        for got in raw["items"]:
            index = labels.index(got["s"])
            if got["major"] == _NEW:
                title = got["new_title"].strip() or meeting.sections[index].title
                if title not in created:
                    majors.append({"title": title, "desc": got["new_desc"].strip()})
                    created[title] = len(majors)
                major = created[title]
            else:
                major = int(got["major"][1:])
            placed.append({"section": f"{meeting.inputs.meeting_id}#{index}", "text": _section(meeting, index, texts), "major": major, "reason": got["reason"]})
    return {"series": series.id, "majors": majors, "placed": placed, "seconds": seconds}


async def _judge(result: dict[str, Any], sol: Any) -> None:
    majors = result["majors"]
    options = [f"M{j}" for j in range(1, len(majors) + 1)] + ["없음"]
    menu = "\n".join(f"M{j} {m['title']} — {m['desc']}" for j, m in enumerate(majors, start=1))
    for start in range(0, len(result["placed"]), 25):
        batch = result["placed"][start : start + 25]
        human = f"대주제 목록:\n{menu}\n\n안건:\n" + "\n".join(f"A{i} {p['text']}" for i, p in enumerate(batch))
        item = {
            "type": "object",
            "properties": {"a": {"type": "string"}, "major": {"type": "string", "enum": options}},
            "required": ["a", "major"],
            "additionalProperties": False,
        }
        schema = {"type": "object", "properties": {"answers": {"type": "array", "items": item}}, "required": ["answers"], "additionalProperties": False}
        sonnet, solved = await asyncio.gather(ask_sonnet(_JUDGE, human, schema), _structured(sol, _JUDGE, human, "Judge", schema))
        for name, got in (("sonnet", sonnet), ("sol", solved)):
            for a in (got or {}).get("answers", []):
                i = int(a["a"][1:])
                if 0 <= i < len(batch):
                    batch[i][name] = a["major"]


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tag", required=True)
    parser.add_argument("--series", required=True)
    args = parser.parse_args()
    wanted = args.series.split(",")
    holdout = set(json.loads((EXPERIMENT_HOME / "holdout-ops.json").read_text())["meetings"])
    series = [s for s in load_all() if s.id in wanted]
    texts = {p.id: p.content for s in series for m in s.meetings for p in m.inputs.proposals}
    model = CodexRegistry("gpt-6-luna", "medium").chat_model(None)
    sol = CodexRegistry("gpt-6-sol", "medium").chat_model(None)
    results = await asyncio.gather(*(_assign(model, s, texts, holdout) for s in series))
    await asyncio.gather(*(_judge(r, sol) for r in results))
    out = EXPERIMENT_HOME / "major-topics" / args.tag
    out.mkdir(parents=True, exist_ok=True)
    for r in results:
        (out / f"{r['series'].replace(':', '_')}.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), "utf-8")
        placed = r["placed"]
        agreed = [p for p in placed if p.get("sonnet") and p.get("sonnet") == p.get("sol")]
        hit = sum(p["sonnet"] == f"M{p['major']}" for p in agreed)
        sizes = Counter(p["major"] for p in placed)
        print(
            f"{r['series']}: 안건 {len(placed)} · 대주제 {len(r['majors'])} (안건 하나짜리 {sum(v == 1 for v in sizes.values())}) · "
            f"판정자 합의 {len(agreed)}/{len(placed)} · luna 일치 {hit}/{len(agreed)} · 호출 초 중앙 {sorted(r['seconds'])[len(r['seconds']) // 2]:.0f}"
        )


if __name__ == "__main__":
    asyncio.run(main())
