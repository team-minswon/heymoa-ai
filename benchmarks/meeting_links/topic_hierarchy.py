"""주제 간 위아래 관계 시제품입니다. 이미 이어진 주제 쌍마다 같은 주제·하위·상위·관련 없음을 회의당 한 번 판정하고 Sonnet 이 채점합니다.

    uv run python -m benchmarks.meeting_links.topic_hierarchy <회차 태그> --meetings id,id
"""

import argparse
import asyncio
import json
from collections import defaultdict
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from benchmarks.meeting_links.codex import CodexRegistry
from benchmarks.meeting_links.data import EXPERIMENT_HOME, load_all
from benchmarks.meeting_links.judge import ask_sonnet
from benchmarks.meeting_links.linking import _PROMPTS

_PROMPT = (_PROMPTS / "topic-hierarchy.md").read_text("utf-8")
_RELATIONS = ["같은 주제", "하위", "상위", "관련 없음"]
_MEMBERS = 5
_JUDGE = (
    "회의 기록 도구가 이번 회의 주제와 지난 회의 주제 사이에 매긴 위아래 관계를 채점합니다. 관계의 뜻은 다음과 같습니다.\n"
    + _PROMPT.split("# 관계")[1].split("# 판단 절차")[0]
    + "\n쌍마다 근거로 볼 때 맞는 관계(correct)를 고르고, 이유를 한 문장으로 씁니다. 주어진 내용에 없는 사실로 판단하지 않습니다."
)


def _topic(meeting: Any, index: int, texts: dict[str, str]) -> str:
    section = meeting.sections[index]
    items = "; ".join(texts[m] for m in section.members[:_MEMBERS] if m in texts)
    return f"「{section.title}」({meeting.date}) 항목: {items}"


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("tag")
    parser.add_argument("--meetings", required=True)
    args = parser.parse_args()
    run = sorted((EXPERIMENT_HOME / "runs").glob(f"*-{args.tag}"))[-1]
    meetings = {m.inputs.meeting_id: m for s in load_all() for m in s.meetings}
    texts = {p.id: p.content for m in meetings.values() for p in m.inputs.proposals}
    pairs: dict[str, list[dict[str, Any]]] = defaultdict(list)
    wanted = set(args.meetings.split(","))
    for pair in map(json.loads, (run / "agenda.jsonl").read_text().splitlines()):
        here = pair["here"].split("#")[0]
        if pair.get("role") == "student" and here in wanted:
            pairs[here].append(pair)
    model = CodexRegistry("gpt-6-luna", "low").chat_model(None)
    out = []
    for meeting_id, items in pairs.items():
        labels = {f"T{i}": p for i, p in enumerate(items, start=1)}
        lines = []
        for lab, p in labels.items():
            here_m, here_i = p["here"].split("#")
            there_m, there_i = p["there"].split("#")
            lines.append(f"{lab} 이번 {_topic(meetings[here_m], int(here_i), texts)}")
            lines.append(f"   지난 {_topic(meetings[there_m], int(there_i), texts)}")
        item = {
            "type": "object",
            "properties": {
                "t": {"type": "string", "enum": list(labels)},
                "reason": {"type": "string"},
                "relation": {"type": "string", "enum": _RELATIONS},
            },
            "required": ["t", "reason", "relation"],
            "additionalProperties": False,
        }
        schema = {"type": "object", "properties": {"pairs": {"type": "array", "items": item}}, "required": ["pairs"], "additionalProperties": False}
        writer = model.with_structured_output({"name": "TopicHierarchy", "schema": schema}, method="json_schema")
        got = await writer.ainvoke([SystemMessage(_PROMPT), HumanMessage("\n".join(lines))])
        judged_schema = {
            "type": "object",
            "properties": {
                "pairs": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "t": {"type": "string", "enum": list(labels)},
                            "reason": {"type": "string"},
                            "correct": {"type": "string", "enum": _RELATIONS},
                        },
                        "required": ["t", "reason", "correct"],
                        "additionalProperties": False,
                    },
                }
            },
            "required": ["pairs"],
            "additionalProperties": False,
        }
        verdict = await ask_sonnet(_JUDGE, "\n".join(lines), judged_schema) or {"pairs": []}
        truth = {v["t"]: v["correct"] for v in verdict["pairs"]}
        for g in got["pairs"]:
            p = labels[g["t"]]
            row = {
                "meeting": meeting_id,
                "here": p["here_title"],
                "there": p["there_title"],
                "relation": g["relation"],
                "correct": truth.get(g["t"]),
                "agenda_grade": p.get("grade"),
                "reason": g["reason"],
            }
            out.append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)
    (EXPERIMENT_HOME / "topic-hierarchy").mkdir(exist_ok=True)
    (EXPERIMENT_HOME / "topic-hierarchy" / f"{args.tag}.jsonl").write_text(
        "\n".join(json.dumps(o, ensure_ascii=False) for o in out)
    )


if __name__ == "__main__":
    asyncio.run(main())
