"""회의 간 관계 요약 시제품입니다. 통과한 연결만 재료로 한 번 불러 문장을 쓰고, Claude Sonnet 이 충실도를 채점합니다.

    uv run python -m benchmarks.meeting_links.relation_summary <회차 태그> [--max-meetings N]

연결 판정을 다시 하지 않습니다. 입력은 그 회차 student 의 유지된 닫음·바꿈 연결과 안건 간 연결입니다.
"""

import argparse
import asyncio
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from benchmarks.meeting_links.codex import CodexRegistry
from benchmarks.meeting_links.data import EXPERIMENT_HOME
from benchmarks.meeting_links.judge import ask_sonnet

_PROMPT = (Path(__file__).parent / "prompts" / "relation-summary.md").read_text("utf-8")
_STRONG = ("대체", "취소", "완료", "해결")
_JUDGE = """회의 기록 도구가 쓴 「지난 회의와의 관계」 요약을 채점합니다. 입력은 요약의 재료가 된 연결 목록과 요약 문장입니다.
- unsupported: 재료에 없는 사실이나 관계를 쓴 문장의 수.
- missing: 재료의 닫음·바꿈 연결 중 요약에서 빠진 것의 수.
- readable: 처음 보는 사람이 무엇이 끝났고 무엇이 바뀌었는지 바로 알 수 있으면 예.
- reason: 한 문장."""


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("tag")
    parser.add_argument("--max-meetings", type=int, default=12)
    args = parser.parse_args()
    run = sorted((EXPERIMENT_HOME / "runs").glob(f"*-{args.tag}"))[-1]
    holdout = set(json.loads((EXPERIMENT_HOME / "holdout-ops.json").read_text())["meetings"])
    strong: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in map(json.loads, (run / "links.jsonl").read_text().splitlines()):
        if row.get("role") == "student" and row["kept"] and row["fate"] in _STRONG:
            if not row["proposal"].startswith("INJ-") and row["meeting"] not in holdout:
                strong[row["meeting"]].append(row)
    agenda: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for pair in map(json.loads, (run / "agenda.jsonl").read_text().splitlines()):
        if pair.get("role") == "student" and pair["fate"] not in _STRONG:
            agenda[pair["here"].split("#")[0]].append(pair)
    meetings = sorted(set(strong) | set(agenda))[: args.max_meetings]
    model = CodexRegistry("gpt-6-luna", "low").chat_model(None)
    out = []
    for meeting in meetings:
        lines = ["[닫음·바꿈 연결]"]
        lines += [
            f"- {r['fate']}: 이번 「{r['text']}」 ← 지난({r['past_date']}) 「{r['past_text']}」"
            for r in strong[meeting]
        ]
        lines.append("[이어진 안건]")
        lines += [f"- 이번 「{p['here_title']}」 ← 지난 「{p['there_title']}」" for p in agenda[meeting]]
        material = "\n".join(lines)
        writer = model.with_structured_output(
            {
                "name": "RelationSummary",
                "schema": {
                    "type": "object",
                    "properties": {"lines": {"type": "array", "items": {"type": "string"}}},
                    "required": ["lines"],
                    "additionalProperties": False,
                },
            },
            method="json_schema",
        )
        got = await writer.ainvoke([SystemMessage(_PROMPT), HumanMessage(material)])
        text = "\n".join(got["lines"])
        schema = {
            "type": "object",
            "properties": {
                "unsupported": {"type": "integer"},
                "missing": {"type": "integer"},
                "readable": {"type": "string", "enum": ["예", "아니오"]},
                "reason": {"type": "string"},
            },
            "required": ["unsupported", "missing", "readable", "reason"],
            "additionalProperties": False,
        }
        verdict = await ask_sonnet(_JUDGE, f"{material}\n\n[요약]\n{text}", schema)
        out.append({"meeting": meeting, "strong": len(strong[meeting]), "agenda": len(agenda[meeting]), "summary": text, "judge": verdict})
        print(json.dumps(out[-1], ensure_ascii=False), flush=True)
    (EXPERIMENT_HOME / "relation-summary" ).mkdir(exist_ok=True)
    (EXPERIMENT_HOME / "relation-summary" / f"{args.tag}.jsonl").write_text(
        "\n".join(json.dumps(o, ensure_ascii=False) for o in out)
    )


if __name__ == "__main__":
    asyncio.run(main())
