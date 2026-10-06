"""주입 사례입니다. 뒤 회의에 지난 항목과 관계가 정해진 발화·명제를 심어 놓침을 잽니다.

정답이 있는 표본은 주입뿐입니다(운영 회의에는 회의 간 연결 정답이 없음). 심는 문장은 teacher 모델이
지난 항목과 그 회의 말투를 보고 짓고, 관계는 코드가 정해서 줍니다. 무관 주입은 같은 주제의 다른 일이라
연결이 나오면 오검출입니다.

    uv run python -m benchmarks.meeting_links.inject --per-series 12

결과는 `EXPERIMENT_HOME/injections/<series>.json` 이고, 실행이 `--inject` 로 읽어 회의에 심습니다.
"""

import argparse
import asyncio
import json
import random
from dataclasses import replace
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from benchmarks.meeting_links.codex import CodexRegistry
from benchmarks.meeting_links.data import EXPERIMENT_HOME, Series, load_all
from benchmarks.meeting_links.inputs import Proposal, Utterance
from benchmarks.meeting_links.propositions import past_items

__all__ = ["apply_injections", "INJECTED_PREFIX"]

INJECTED_PREFIX = "INJ-"
_FOLDER = EXPERIMENT_HOME / "injections"
_PLAN = {  # 관계 → 지난 항목 종류, 심는 명제 종류
    "대체": ("DECISION", "DECISION"),
    "취소": ("DECISION", "DECISION"),
    "완료": ("ACTION_ITEM", "STATUS_REPORT"),
    "해결": ("QUESTION", "DECISION"),
    "승계": ("ISSUE", "ISSUE"),
    "무관": (None, "DECISION"),
}
_SYSTEM = """회의 녹취에 자연스럽게 끼워 넣을 발화 한 줄과, 그 발화에서 뽑을 명제 한 문장을 짓습니다.
- 발화는 그 회의 참석자가 실제로 할 법한 한국어 구어입니다. 앞뒤 발화의 말투를 따릅니다.
- 지시한 관계가 근거만으로 분명히 드러나야 합니다. 대체·취소는 팀이 정하는 말, 완료·해결은 끝났다는 말, 승계는 같은 일이 아직 열려 있다는 말입니다.
- 무관이면 지난 항목과 주제는 가깝지만 다른 대상·다른 일을 정하는 말입니다.
- 지난 항목의 문장을 그대로 베끼지 않습니다."""


def apply_injections(series: Series) -> tuple[Series, list[dict[str, Any]]]:
    """저장된 주입을 회의 끝에 발화·명제로 붙인 묶음과 정답 목록을 돌려줍니다."""
    path = _FOLDER / f"{series.id.replace(':', '_')}.json"
    if not path.exists():
        return series, []
    cases = json.loads(path.read_text("utf-8"))
    meetings = list(series.meetings)
    for case in cases:
        index = next(i for i, m in enumerate(meetings) if m.inputs.meeting_id == case["meeting"])
        inputs = meetings[index].inputs
        sequence = max((u.sequence for u in inputs.utterances), default=0) + 1
        utterance = Utterance(sequence, case["speaker"], case["utterance"])
        proposal = Proposal(
            case["id"], case["kind"], case["proposition"], "OPEN", (sequence,), None
        )
        meetings[index] = replace(
            meetings[index],
            inputs=replace(
                inputs,
                utterances=(*inputs.utterances, utterance),
                proposals=(*inputs.proposals, proposal),
            ),
        )
    return replace(series, meetings=tuple(meetings)), cases


async def _generate(
    series: Series, per_series: int, model: Any, rng: random.Random
) -> list[dict[str, Any]]:
    """묶음 하나의 사례를 한 호출로 짓습니다. 사례마다 부르지 않습니다."""
    plans = []
    fates = list(_PLAN)
    for n in range(per_series):
        fate = fates[n % len(fates)]
        past_kind, kind = _PLAN[fate]
        later = rng.randrange(1, len(series.meetings))
        pool = [it for m in series.meetings[:later] for it in past_items(m.inputs, m.date)]
        pool = [it for it in pool if past_kind is None or it.kind == past_kind] or pool
        if pool:
            plans.append((f"S{n}", n, fate, kind, rng.choice(pool), series.meetings[later]))
    if not plans:
        return []
    lines = []
    for label, _, fate, kind, target, meeting in plans:
        lines += [
            f"[{label}] 관계: {fate} · 심을 명제 종류: {kind}",
            f"  지난 항목({target.kind}, {target.meeting_date}): {target.content}",
            "  이번 회의 마지막 발화들:",
            *[f"  - {u.speaker or '?'}: {u.text[:200]}" for u in meeting.inputs.utterances[-4:]],
        ]
    item = {
        "type": "object",
        "properties": {
            "label": {"type": "string", "enum": [p[0] for p in plans]},
            "speaker": {"type": "string"},
            "utterance": {"type": "string"},
            "proposition": {"type": "string"},
        },
        "required": ["label", "speaker", "utterance", "proposition"],
        "additionalProperties": False,
    }
    schema = {
        "type": "object",
        "properties": {"cases": {"type": "array", "items": item}},
        "required": ["cases"],
        "additionalProperties": False,
    }
    runnable = model.with_structured_output(
        {"name": "Injections", "schema": schema}, method="json_schema"
    )
    try:
        raw = await runnable.ainvoke(
            [
                SystemMessage(_SYSTEM + "\n- 사례마다 하나씩, 라벨을 그대로 붙여 냅니다."),
                HumanMessage("\n".join(lines)),
            ]
        )
    except Exception:  # noqa: BLE001 - 이 묶음은 다음 바퀴에 다시 짓습니다
        return []
    made = {c["label"]: c for c in raw["cases"]}
    cases = []
    for label, n, fate, kind, target, meeting in plans:
        if label not in made:
            continue
        got = made[label]
        cases.append(
            {
                "id": f"{INJECTED_PREFIX}{series.id}-{n}",
                "source": series.source,
                "meeting": meeting.inputs.meeting_id,
                "kind": kind,
                "fate": fate,
                "target": None if fate == "무관" else target.id,
                "decoy": target.id if fate == "무관" else None,
                "speaker": got["speaker"],
                "utterance": got["utterance"],
                "proposition": got["proposition"],
            }
        )
    return cases


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--per-series", type=int, default=12)
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    _FOLDER.mkdir(parents=True, exist_ok=True)
    model = CodexRegistry("gpt-6-sol", "medium").chat_model(None)
    for series in load_all():
        path = _FOLDER / f"{series.id.replace(':', '_')}.json"
        if path.exists():
            continue
        cases = await _generate(
            series, args.per_series, model, random.Random(f"{args.seed}:{series.id}")
        )
        path.write_text(json.dumps(cases, ensure_ascii=False, indent=1), "utf-8")
        print(series.id, len(cases))


if __name__ == "__main__":
    asyncio.run(main())
