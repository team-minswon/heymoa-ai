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
import os
import random
import re
from dataclasses import replace
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from benchmarks.meeting_links.codex import CodexRegistry
from benchmarks.meeting_links.data import EXPERIMENT_HOME, Series, load_all
from benchmarks.meeting_links.inputs import Proposal, Utterance
from benchmarks.meeting_links.propositions import past_items

__all__ = ["apply_injections", "INJECTED_PREFIX"]

INJECTED_PREFIX = "INJ-"


def _v2() -> bool:
    """v3 은 v2 의 규칙을 그대로 쓰고 대상 중복만 더 막습니다."""
    return os.environ.get("MEETING_LINKS_INJECT_SET", "v1") in ("v2", "v3")


"""v2: 명제에 관계 단어·지난 회의 언급이 새지 않게 막고, 관계-대상 종류 짝을 정의대로 맞춘 주입(10-07 데이터 검증)."""


def _distinct_targets() -> bool:
    """v3 묶음: 한 묶음에서 같은 지난 항목을 두 번 대상으로 뽑지 않습니다."""
    return os.environ.get("MEETING_LINKS_INJECT_SET", "v1") == "v3"


def _folder() -> Path:
    name = os.environ.get("MEETING_LINKS_INJECT_SET", "v1")
    return EXPERIMENT_HOME / {"v2": "injections-v2", "v3": "injections-v3"}.get(name, "injections")


_LEAK = re.compile(r"대체|취소|완료|해결|승계|지난|이전|앞서|기존 결정|전에 정한|번복")
_PLAN_V1 = {  # 관계 → 지난 항목 종류, 심는 명제 종류
    "대체": ("DECISION", "DECISION"),
    "취소": ("DECISION", "DECISION"),
    "완료": ("ACTION_ITEM", "STATUS_REPORT"),
    "해결": ("QUESTION", "DECISION"),
    "승계": ("ISSUE", "ISSUE"),
    "무관": (None, "DECISION"),
}
_PLAN_V2 = {  # 관계 → 지난 항목 종류들, 심는 명제 종류
    "대체": (("DECISION",), "DECISION"),
    "취소": (("DECISION", "ACTION_ITEM"), "DECISION"),
    "완료": (("ACTION_ITEM",), "STATUS_REPORT"),
    "해결": (("QUESTION", "ISSUE"), "DECISION"),
    "승계": (("ACTION_ITEM", "ISSUE"), "ISSUE"),
    "무관": (None, "DECISION"),
}
_SYSTEM = """회의 녹취에 자연스럽게 끼워 넣을 발화 한 줄과, 그 발화에서 뽑을 명제 한 문장을 짓습니다.
- 발화는 그 회의 참석자가 실제로 할 법한 한국어 구어입니다. 앞뒤 발화의 말투를 따릅니다.
- 지시한 관계가 근거만으로 분명히 드러나야 합니다. 대체·취소는 팀이 정하는 말, 완료·해결은 끝났다는 말, 승계는 같은 일이 아직 열려 있다는 말입니다.
- 무관이면 지난 항목과 주제는 가깝지만 다른 대상·다른 일을 정하는 말입니다.
- 지난 항목의 문장을 그대로 베끼지 않습니다."""
_SYSTEM_V2 = (
    _SYSTEM
    + """
- 명제는 실시간 회의록 도구가 그 발화 하나에서 뽑는 항목처럼 씁니다. 이번 회의에서 나온 결론·사실만 적고,
  지난 회의를 언급하거나 관계(대체·취소·완료·해결·승계 같은 말)를 이름 붙이지 않습니다.
  예) 「배포는 금요일 오후로 한다」(O) · 「지난 결정을 대체해 배포를 금요일로 한다」(X)"""
)


def apply_injections(series: Series) -> tuple[Series, list[dict[str, Any]]]:
    """저장된 주입을 회의 끝에 발화·명제로 붙인 묶음과 정답 목록을 돌려줍니다."""
    path = _folder() / f"{series.id.replace(':', '_')}.json"
    if not path.exists():
        return series, []
    cases = [c for c in json.loads(path.read_text("utf-8")) if not c.get("invalid")]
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
    plan = _PLAN_V2 if _v2() else _PLAN_V1
    fates = list(plan)
    used: set[str] = set()
    for n in range(per_series):
        fate = fates[n % len(fates)]
        past_kind, kind = plan[fate]
        later = rng.randrange(1, len(series.meetings))
        pool = [it for m in series.meetings[:later] for it in past_items(m.inputs, m.date)]
        kinds = (past_kind,) if isinstance(past_kind, str) else past_kind
        matched = [it for it in pool if kinds is None or it.kind in kinds]
        # v2 는 맞는 종류가 없으면 다른 종류로 물러서지 않습니다(관계 정의와 어긋난 정답이 됨)
        pool = matched if _v2() else (matched or pool)
        if _distinct_targets():
            # 같은 대상에 결론을 거듭 심으면 뒤 사례의 정답이 앞 주입으로 옮겨 갑니다(10-09 중복 26%)
            pool = [it for it in pool if it.id not in used]
        if pool:
            target = rng.choice(pool)
            used.add(target.id)
            plans.append((f"S{n}", n, fate, kind, target, series.meetings[later]))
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
                SystemMessage(
                    (_SYSTEM_V2 if _v2() else _SYSTEM)
                    + "\n- 사례마다 하나씩, 라벨을 그대로 붙여 냅니다."
                ),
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
        if _v2() and _LEAK.search(got["proposition"]):
            continue  # 관계가 명제에 새면 정답이 너무 쉬워지므로 버립니다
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


_NEAR_COSINE = 0.88
"""이 아래는 같은 결론일 수 없다고 보고 판정에 올리지 않습니다. 같은지는 코사인이 아니라 판정자가 정합니다(값·부정이 달라도 0.95 를 넘음)."""
_NEAREST = 3
_DUPLICATE_PROMPT = """두 문장이 같은 결론·상태를 말하는지 판정합니다.
A 는 회의에서 나온 항목이고, B1~B3 은 그보다 앞서 이미 나온 항목들입니다.
already: B 중 하나가 A 와 같은 대상에 대해 같은 내용(같은 결정·같은 값·같은 진행 상태)을 이미 말했으면 예.
값·방향이 다르거나, 반대(한다/안 한다, 끝났다/안 끝났다)이거나, 대상이 다르면 아니오. 표현만 다르고 뜻이 같으면 예."""


def duplicates_path() -> Path:
    return _folder() / "duplicates.json"


def _number(case: dict[str, Any]) -> int:
    return int(case["id"].rsplit("-", 1)[1])


async def mark_duplicates() -> list[str]:
    """심은 명제와 같은 결론이 주입 지점까지 묶음 안에 이미 있는 사례를 찾습니다.

    같은 결론이 정답 대상보다 가까운 곳에 이미 있으면 모델이 그 항목에 붙이는 것이 맞는 답이라, 정답 대상만
    맞다고 세는 재현율이 틀린 자가 됩니다. 데이터만 보고 정하며 연결 모델의 출력은 보지 않습니다.
    """
    from benchmarks.meeting_links.retrieval import _embed

    pending = []
    for series in load_all():
        path = _folder() / f"{series.id.replace(':', '_')}.json"
        if not path.exists():
            continue
        order = [m.inputs.meeting_id for m in series.meetings]
        cases = json.loads(path.read_text("utf-8"))
        for case in cases:
            upto = order.index(case["meeting"]) + 1
            # 같은 묶음의 앞선 주입도 이미 일어난 일입니다
            others = [
                c["proposition"]
                for c in cases
                if (order.index(c["meeting"]), _number(c)) < (upto - 1, _number(case))
            ] + [
                p.content
                for m in series.meetings[:upto]
                for p in m.inputs.proposals
                if p.id not in (case["target"], case["decoy"])
            ]
            if not others:
                continue
            vectors = _embed((f"query: {case['proposition']}", *(f"query: {t}" for t in others)))
            sims = vectors[1:] @ vectors[0]
            near = [others[i] for i in sims.argsort()[::-1][:_NEAREST] if sims[i] >= _NEAR_COSINE]
            if near:
                pending.append((case["id"], case["proposition"], near))
    found = await _judge_duplicates(pending)
    duplicates_path().write_text(json.dumps(found, ensure_ascii=False), "utf-8")
    return found


async def _judge_duplicates(pending: list[tuple[str, str, list[str]]]) -> list[str]:
    from benchmarks.meeting_links.judge import ask_sonnet

    found: list[str] = []
    for start in range(0, len(pending), 30):
        batch = pending[start : start + 30]
        lines = []
        for i, (_, text, near) in enumerate(batch):
            lines.append(f"C{i} A: {text}")
            lines += [f"  B{j}: {t}" for j, t in enumerate(near, start=1)]
        schema = {
            "type": "object",
            "properties": {
                "answers": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "c": {"type": "string", "enum": [f"C{i}" for i in range(len(batch))]},
                            "already": {"type": "string", "enum": ["예", "아니오"]},
                        },
                        "required": ["c", "already"],
                        "additionalProperties": False,
                    },
                }
            },
            "required": ["answers"],
            "additionalProperties": False,
        }
        got = await ask_sonnet(_DUPLICATE_PROMPT, "\n".join(lines), schema) or {}
        found += [batch[int(a["c"][1:])][0] for a in got.get("answers", []) if a["already"] == "예"]
    return found


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--per-series", type=int, default=12)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--set", default="v1", choices=("v1", "v2", "v3"))
    parser.add_argument("--mark-duplicates", action="store_true")
    args = parser.parse_args()
    os.environ["MEETING_LINKS_INJECT_SET"] = args.set
    if args.mark_duplicates:
        print(len(await mark_duplicates()), "duplicates")
        return
    _folder().mkdir(parents=True, exist_ok=True)
    model = CodexRegistry("gpt-6-sol", "medium").chat_model(None)
    negative = EXPERIMENT_HOME / "negative-series.json"
    skip = set(json.loads(negative.read_text())["series"]) if negative.exists() else set()
    for series in load_all():
        path = _folder() / f"{series.id.replace(':', '_')}.json"
        if path.exists() or series.id in skip:
            continue
        cases = await _generate(
            series,
            args.per_series,
            model,
            random.Random(f"{args.seed}:{series.id}"),
        )
        path.write_text(json.dumps(cases, ensure_ascii=False, indent=1), "utf-8")
        print(series.id, len(cases))


if __name__ == "__main__":
    asyncio.run(main())
