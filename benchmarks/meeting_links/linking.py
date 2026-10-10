"""회의 간 연결 판정 두 단계입니다. 후보 단계가 가설을 세우고, 검증 단계가 조건에 답하면 코드가 거릅니다.

모델의 관계 라벨을 그대로 믿지 않습니다. 관계마다 필요한 조건(`REQUIRED`)이 모두 `예`일 때만 연결을
냅니다 — 사람 검토가 없어서 틀린 연결이 연결 없음보다 나쁘기 때문입니다.
"""

import asyncio
import json
import math
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from benchmarks.meeting_links.data import Meeting, Series
from benchmarks.meeting_links.propositions import PastItem, past_items, rank_candidates

__all__ = ["FATES", "REQUIRED", "Link", "MeetingResult", "link_series", "load_prompts"]

_PROMPTS = Path(__file__).parent / "prompts"
_TARGET_KINDS = frozenset({"DECISION", "ACTION_ITEM", "QUESTION", "ISSUE", "STATUS_REPORT"})
_CANDIDATES_PER_PROPOSAL = 5
_MAX_CANDIDATE_CALLS = 10
_MAX_VERIFY_CALLS = 5
"""두 단계 상한의 합이 회의당 호출 상한(15, 10-06 사용자 확정)입니다."""
_EVIDENCE_LINES = 3
_LINE_CHARS = 220
_NONE = "없음"
_ANSWERS = ("예", "아니오", "모름")
_QUESTIONS = (
    "same_target",
    "specific_target",
    "team_decided",
    "closed",
    "same_event",
    "state_changed",
)

FATES = ("대체", "취소", "완료", "해결", "승계", "의존", "보강", "재언급", "새항목")
REQUIRED: Mapping[str, tuple[str, ...]] = {
    "대체": ("same_target", "team_decided"),
    "취소": ("same_target", "team_decided"),
    "완료": ("same_target", "closed"),
    "해결": ("same_target", "closed"),
    "승계": ("same_target", "same_event"),
    "의존": ("specific_target",),
    "보강": ("same_target", "specific_target", "state_changed"),
    "재언급": ("same_target", "specific_target"),
}


@dataclass(frozen=True, slots=True)
class Link:
    meeting_id: str
    proposal_id: str
    proposal_kind: str
    proposal_text: str
    proposal_evidence: tuple[int, ...]
    past: PastItem
    fate: str
    reason: str
    answers: Mapping[str, str]
    kept: bool
    dropped_by: tuple[str, ...]
    """`예`가 아니어서 연결을 막은 조건입니다."""


@dataclass(slots=True)
class MeetingResult:
    meeting_id: str
    links: list[Link] = field(default_factory=list)
    calls: int = 0
    errors: list[str] = field(default_factory=list)
    traces: list[dict[str, Any]] = field(default_factory=list)
    """호출마다 단계·걸린 초·입력 글자·출력 글자입니다. 운영의 지연·토큰을 어림합니다."""
    started: float = field(default_factory=time.monotonic)
    finished: float = 0.0


def load_prompts() -> tuple[str, str]:
    return (_PROMPTS / "candidate.md").read_text("utf-8"), (_PROMPTS / "verify.md").read_text(
        "utf-8"
    )


async def link_series(
    model: BaseChatModel, series: Series, prompts: tuple[str, str], gate: asyncio.Semaphore
) -> list[MeetingResult]:
    """묶음의 둘째 회의부터 앞선 회의 전부를 후보 풀로 판정합니다."""
    by_id = {m.inputs.meeting_id: m for m in series.meetings}
    jobs = []
    for index, meeting in enumerate(series.meetings[1:], start=1):
        pool = [
            item for past in series.meetings[:index] for item in past_items(past.inputs, past.date)
        ]
        jobs.append(_link_meeting(model, meeting, pool, by_id, prompts, gate))
    return list(await asyncio.gather(*jobs))


async def _link_meeting(
    model: BaseChatModel,
    meeting: Meeting,
    pool: Sequence[PastItem],
    by_id: Mapping[str, Meeting],
    prompts: tuple[str, str],
    gate: asyncio.Semaphore,
) -> MeetingResult:
    result = MeetingResult(meeting.inputs.meeting_id)
    targets = [p for p in meeting.inputs.proposals if p.kind in _TARGET_KINDS]
    ranked = [(p, rank_candidates(p, pool, _CANDIDATES_PER_PROPOSAL)) for p in targets]
    ranked = [(p, c) for p, c in ranked if c]
    if not ranked:
        return result
    size = max(12, math.ceil(len(ranked) / _MAX_CANDIDATE_CALLS))
    chunks = [ranked[i : i + size] for i in range(0, len(ranked), size)]
    hypotheses: list[tuple[Any, PastItem, str, str]] = []
    for found in await asyncio.gather(
        *(_candidates(model, meeting, c, prompts[0], gate, result) for c in chunks)
    ):
        hypotheses.extend(found)
    size = max(10, math.ceil(len(hypotheses) / _MAX_VERIFY_CALLS))
    batches = [hypotheses[i : i + size] for i in range(0, len(hypotheses), size)]
    for links in await asyncio.gather(
        *(_verify(model, meeting, b, by_id, prompts[1], gate, result) for b in batches)
    ):
        result.links.extend(links)
    return result


async def _candidates(
    model: BaseChatModel,
    meeting: Meeting,
    chunk: Sequence[tuple[Any, tuple[PastItem, ...]]],
    prompt: str,
    gate: asyncio.Semaphore,
    result: MeetingResult,
) -> list[tuple[Any, PastItem, str, str]]:
    plabels = {f"P{i}": p for i, (p, _) in enumerate(chunk, start=1)}
    pool: dict[str, PastItem] = {}
    for _, cands in chunk:
        for item in cands:
            pool.setdefault(item.id, item)
    clabels = {f"C{i}": item for i, item in enumerate(pool.values(), start=1)}
    back = {item.id: label for label, item in clabels.items()}
    lines = ["[지난 회의 항목]"]
    lines += [f"{lab} ({it.kind}, {it.meeting_date}) {it.content}" for lab, it in clabels.items()]
    lines.append("\n[이번 회의 명제]")
    for (lab, p), (_, cands) in zip(plabels.items(), chunk, strict=True):
        lines.append(f"{lab} ({p.kind}) {p.content}")
        lines += [f"  근거 {s}" for s in _evidence(meeting, p.sequences)]
        lines.append(f"  검색 후보: {', '.join(back[c.id] for c in cands)}")
    schema = {
        "type": "object",
        "properties": {
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "p": {"type": "string", "enum": list(plabels)},
                        "c": {"type": "string", "enum": [*clabels, _NONE]},
                        "reason": {"type": "string"},
                        "fate": {"type": "string", "enum": list(FATES)},
                    },
                    "required": ["p", "c", "reason", "fate"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["items"],
        "additionalProperties": False,
    }
    raw = await _call(model, prompt, "\n".join(lines), "Candidates", schema, gate, result)
    found, seen = [], set()
    for item in (raw or {}).get("items", []):
        p, c = plabels.get(item["p"]), clabels.get(item["c"])
        if p is None or c is None or item["fate"] == "새항목" or item["p"] in seen:
            continue
        seen.add(item["p"])
        found.append((p, c, item["fate"], item["reason"]))
    return found


async def _verify(
    model: BaseChatModel,
    meeting: Meeting,
    batch: Sequence[tuple[Any, PastItem, str, str]],
    by_id: Mapping[str, Meeting],
    prompt: str,
    gate: asyncio.Semaphore,
    result: MeetingResult,
) -> list[Link]:
    hlabels = {f"H{i}": h for i, h in enumerate(batch, start=1)}
    lines = []
    for lab, (p, past, fate, _) in hlabels.items():
        lines.append(f"{lab} 가설 관계: {fate}")
        lines.append(f"  이번 명제 ({p.kind}) {p.content}")
        lines += [f"    근거 {s}" for s in _evidence(meeting, p.sequences)]
        lines.append(f"  지난 항목 ({past.kind}, {past.meeting_date}) {past.content}")
        lines += [f"    근거 {s}" for s in _evidence(by_id[past.meeting_id], past.sequences)]
    answer = {"type": "string", "enum": list(_ANSWERS)}
    schema = {
        "type": "object",
        "properties": {
            "answers": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "h": {"type": "string", "enum": list(hlabels)},
                        **dict.fromkeys(_QUESTIONS, answer),
                        "reason": {"type": "string"},
                    },
                    "required": ["h", *_QUESTIONS, "reason"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["answers"],
        "additionalProperties": False,
    }
    raw = await _call(model, prompt, "\n".join(lines), "Verification", schema, gate, result)
    answered = {a["h"]: a for a in (raw or {}).get("answers", [])}
    links = []
    for lab, (p, past, fate, reason) in hlabels.items():
        got = answered.get(lab, {})
        answers = {q: got.get(q, "모름") for q in _QUESTIONS}
        if fate == "완료" and past.kind == "DECISION":
            # 결정은 구현돼도 계속 유효하므로 닫지 않고 이어짐(승계)으로 둡니다(10-10 사용자 정의)
            fate = "승계"
        blocked = tuple(q for q in REQUIRED[fate] if answers[q] != "예")
        links.append(
            Link(
                meeting.inputs.meeting_id,
                p.id,
                p.kind,
                p.content,
                p.sequences,
                past,
                fate,
                got.get("reason", reason),
                answers,
                not blocked,
                blocked,
            )
        )
    return links


async def _call(
    model: BaseChatModel,
    system: str,
    human: str,
    name: str,
    schema: dict[str, Any],
    gate: asyncio.Semaphore,
    result: MeetingResult,
) -> dict[str, Any] | None:
    """실패는 그 호출의 가설만 잃습니다. 회의 전체를 버리지 않습니다."""
    runnable = model.with_structured_output({"name": name, "schema": schema}, method="json_schema")
    async with gate:
        result.calls += 1
        for attempt in range(3):
            try:
                begun = time.monotonic()
                got = await runnable.ainvoke([SystemMessage(system), HumanMessage(human)])
                usage = got.pop("__usage", None) if isinstance(got, dict) else None
                result.traces.append(
                    {
                        "step": name,
                        "seconds": round(time.monotonic() - begun, 1),
                        "input_chars": len(system) + len(human),
                        "output_chars": len(json.dumps(got, ensure_ascii=False)),
                        **({"tokens": usage} if usage else {}),
                    }
                )
                result.finished = time.monotonic()
                return got  # type: ignore[return-value]
            except Exception as error:  # noqa: BLE001 - 실패 사유를 기록하고 그 호출만 버립니다
                if attempt == 2:
                    result.errors.append(f"{name}: {error!r}"[:300])
                await asyncio.sleep(10 * (attempt + 1))
    return None


def _evidence(meeting: Meeting, sequences: Sequence[int]) -> list[str]:
    text = {u.sequence: u for u in meeting.inputs.utterances}
    return [
        f"#{s} {text[s].speaker or '?'}: {text[s].text[:_LINE_CHARS]}"
        for s in list(sequences)[:_EVIDENCE_LINES]
        if s in text
    ]
