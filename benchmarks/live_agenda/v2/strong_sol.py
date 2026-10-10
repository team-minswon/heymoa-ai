"""회의 간 연결의 강한 관계(닫음·바꿈)를 sol 로 독립 재판정합니다(회의 간 연결 세션 요청, 10-10).

    uv run python -m benchmarks.live_agenda.v2.strong_sol lm-r1,lm-r2

Sonnet 의 판정(줄의 `correct`)과 갈래(닫음·바꿈·이어짐·연결 없음)가 같은지 봅니다. 관계 정의는 회의 간 연결
실험의 `relations.md` 를 그대로 씁니다. 근거 발화는 묶음 json 의 발화 본문에서 찾아 붙입니다.
"""

import asyncio
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from benchmarks.live_agenda.run import HOME
from benchmarks.live_agenda.timed import note
from benchmarks.live_agenda.v2.models import Codex

_SRC = HOME.parent / "cross-meeting-links"
_DEF = (
    Path.home()
    / "Projects/HeyMoa/heymoa-ai/.worktrees/exp-cross-meeting-links/benchmarks/meeting_links/prompts/relations.md"
)
_OUT = _SRC / "reviews" / "lm-strong-sol.jsonl"
_TYPES = ["완료", "해결", "대체", "취소", "승계", "의존", "보강", "재언급", "연결 없음"]
_CLASS = {"완료": "닫음", "해결": "닫음", "대체": "바꿈", "취소": "바꿈", "연결 없음": "연결 없음"}
_PER_CALL = 8
_SYSTEM = """# 역할

서로 다른 두 회의의 명제 한 쌍을 보고, 이번 명제가 지난 항목과 어떤 관계인지 판정합니다.

# 목적

이 판정으로 회의 간 연결이 사용자에게 맞는 갈래로 보이는지 잽니다. 정의에 맞는 관계를
그대로 고릅니다.

# 관계 정의

{definitions}

어느 관계에도 해당하지 않으면 「연결 없음」입니다.

# 절차

1. 지난 항목과 이번 명제, 각 근거 발화를 읽습니다.
2. 두 명제가 같은 개별 일·질문·결정을 다루는지 먼저 봅니다. 아니면 연결 없음입니다.
3. 같은 일이면 정의에서 가장 맞는 관계 하나를 고릅니다.

# 출력

- `items`: 쌍마다 `id`, `type`(관계 이름 하나), `reason`(근거 한 문장)
"""


def main() -> None:
    asyncio.run(_run(sys.argv[1].split(",")))


def _utterances() -> dict[str, list[str]]:
    out = {}
    for path in [*(_SRC / "series").glob("*.json"), *(_SRC / "series-ops").glob("*.json")]:
        for m in json.loads(path.read_text("utf-8"))["meetings"]:
            out[m["id"]] = [f"[{sp}] {t}" for _, sp, t in m["utterances"]]
    return out


def _lines(utt: dict[str, list[str]], meeting: str, seqs: list[int]) -> str:
    rows = utt.get(meeting, [])
    picked = [rows[s - 1][:200] for s in seqs[:3] if 0 < s <= len(rows)]
    return " / ".join(picked) or "(발화 본문 없음)"


def _targets(tags: list[str]) -> list[dict[str, Any]]:
    hold = set(json.loads((_SRC / "holdout-ops.json").read_text("utf-8"))["meetings"])
    hold |= set(json.loads((_SRC / "negative-series.json").read_text("utf-8"))["meetings"])
    seen: dict[str, dict[str, Any]] = {}
    for tag in tags:
        for path in sorted((_SRC / "runs").glob(f"*-{tag}/links.jsonl")):
            for line in path.read_text("utf-8").splitlines():
                r = json.loads(line)
                if (
                    r["role"] == "student"
                    and r["kept"]
                    and r["fate"] in ("완료", "해결", "대체", "취소")
                    and not r["proposal"].startswith("INJ-")
                    and r["meeting"] not in hold
                ):
                    seen.setdefault(r["key"], r)
    return list(seen.values())


async def _run(tags: list[str]) -> None:
    system = _SYSTEM.replace("{definitions}", _DEF.read_text("utf-8"))
    rows, utt, sol = _targets(tags), _utterances(), Codex("sol")
    schema = {
        "type": "object",
        "properties": {
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "type": {"type": "string", "enum": _TYPES},
                        "reason": {"type": "string"},
                    },
                    "required": ["id", "type", "reason"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["items"],
        "additionalProperties": False,
    }
    gate = asyncio.Semaphore(3)

    async def ask(chunk: list[dict[str, Any]]) -> dict[str, str]:
        human = "\n\n".join(
            f"Q{n}\n지난 항목({r['past_kind']}, {r['past_date']}): {r['past_text']}\n  근거: "
            f"{_lines(utt, r['past_meeting'], r['past_evidence'])}\n이번 명제({r['kind']}): {r['text']}\n  근거: "
            f"{_lines(utt, r['meeting'], r['evidence'])}"
            for n, r in enumerate(chunk, start=1)
        )
        async with gate:
            out = await sol.ask(system, human, schema)
        got = {i["id"]: i["type"] for i in (out or {}).get("items", [])}
        return {r["key"]: got.get(f"Q{n}") for n, r in enumerate(chunk, start=1)}

    chunks = [rows[i : i + _PER_CALL] for i in range(0, len(rows), _PER_CALL)]
    answers: dict[str, str | None] = {}
    for got in await asyncio.gather(*(ask(c) for c in chunks)):
        answers.update(got)
    out, wrong, total, agree = [], Counter(), Counter(), 0
    for r in rows:
        sol_type = answers.get(r["key"])
        sol_class = _CLASS.get(sol_type or "", "이어짐") if sol_type else None
        sonnet_class = _CLASS.get(r.get("correct") or "", "이어짐") if r.get("correct") else None
        ok = sol_class is not None and sol_class == _CLASS[r["fate"]]
        total[r["source"]] += 1
        wrong[r["source"]] += not ok
        agree += sol_class is not None and sol_class == sonnet_class
        out.append(
            {
                "key": r["key"],
                "source": r["source"],
                "fate": r["fate"],
                "sonnet_correct": r.get("correct"),
                "sol_type": sol_type,
                "sol_class": sol_class,
                "agree": sol_class == sonnet_class,
            }
        )
    summary = {
        "summary": True,
        "evidence": "명제 문장 + 근거 발화(묶음 json 본문, 앞 3개·200자)",
        "sol_wrong": {s: f"{wrong[s]}/{total[s]}" for s in total},
        "agree_rate": f"{agree}/{len(rows)}",
        "unanswered": sum(1 for r in out if r["sol_type"] is None),
    }
    _OUT.parent.mkdir(parents=True, exist_ok=True)
    _OUT.write_text(
        "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in [*out, summary]), "utf-8"
    )
    note(f"강한 관계 sol 재판정: {json.dumps(summary, ensure_ascii=False)}")


if __name__ == "__main__":
    main()
