"""회의 간 연결 판정 두 단계입니다. 후보 단계가 가설을 세우고, 검증 단계가 조건에 답하면 코드가 거릅니다.

모델의 관계 라벨을 그대로 믿지 않습니다. 관계마다 필요한 조건(`REQUIRED`)이 모두 `예`일 때만 연결을
냅니다 — 사람 검토가 없어서 틀린 연결이 연결 없음보다 나쁘기 때문입니다.
"""

import asyncio
import functools
import json
import math
import os
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from benchmarks.meeting_links.data import Meeting, Series
from benchmarks.meeting_links.propositions import PastItem, past_items, rank_candidates
from benchmarks.meeting_links.retrieval import rank_candidates_rrf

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
    structure: list[dict[str, Any]] = field(default_factory=list)
    """CS: 이 회의를 붙인 뒤의 프로젝트 압축 구조입니다."""
    attach: list[dict[str, Any]] = field(default_factory=list)
    """호출마다 단계·걸린 초·입력 글자·출력 글자입니다. 운영의 지연·토큰을 어림합니다."""
    started: float = field(default_factory=time.monotonic)
    finished: float = 0.0


def load_prompts() -> tuple[str, str]:
    if "pe" in _features():
        # PE 는 student 쪽 관계 문단을 따로 둡니다. 판정자가 쓰는 relations.md 는 루브릭이라 그대로 둡니다
        return _with_relations("candidate-pe.md", "relations-pe.md"), _with_relations(
            "verify-pe.md", "relations-pe.md"
        )
    if "v3" in _features():
        return _with_relations("candidate-v3.md"), _with_relations("verify-v3.md")
    # P2: 관계를 지난 항목의 상태 변화 순서(닫힘 → 뒤집힘 → 이어짐 → 그대로)로 판별합니다
    candidate = "candidate-p2.md" if "p2" in _features() else "candidate.md"
    return (_PROMPTS / candidate).read_text("utf-8"), (_PROMPTS / "verify.md").read_text("utf-8")


def _with_relations(name: str, source: str = "relations.md") -> str:
    """V3: 관계 정의는 `relations.md` 한 곳에 두고 세 프롬프트가 같은 문단을 씁니다."""
    relations = (_PROMPTS / source).read_text("utf-8").strip()
    return (_PROMPTS / name).read_text("utf-8").replace("{relations}", relations)


async def link_series(
    model: BaseChatModel, series: Series, prompts: tuple[str, str], gate: asyncio.Semaphore
) -> list[MeetingResult]:
    """묶음의 둘째 회의부터 앞선 회의 전부를 후보 풀로 판정합니다."""
    if "cs" in _features():
        return await _link_series_structured(model, series, prompts, gate)
    by_id = {m.inputs.meeting_id: m for m in series.meetings}
    jobs = []
    for index, meeting in enumerate(series.meetings[1:], start=1):
        pool = [
            item for past in series.meetings[:index] for item in past_items(past.inputs, past.date)
        ]
        jobs.append(_link_meeting(model, meeting, pool, by_id, prompts, gate))
    return list(await asyncio.gather(*jobs))


async def _link_series_structured(
    model: BaseChatModel, series: Series, prompts: tuple[str, str], gate: asyncio.Semaphore
) -> list[MeetingResult]:
    """CS: 회의를 시간 순서로 하나씩 압축 구조에 붙입니다. 묶음끼리는 병렬입니다."""
    from benchmarks.meeting_links.structure import Structure

    by_id = {m.inputs.meeting_id: m for m in series.meetings}
    structure = Structure()
    results = []
    first = series.meetings[0]
    for title, items in _topics(first):
        structure.attach(first.inputs.meeting_id, first.date, title, items, None, "새 줄기")
    for meeting in series.meetings[1:]:
        result = await _link_meeting(model, meeting, structure.pool(), by_id, prompts, gate)
        await _attach_topics(model, meeting, structure, result, gate)
        for link in result.links:
            if link.kept:
                structure.apply_link(meeting.date, link.past.id, link.fate, link.proposal_text)
        result.structure = structure.snapshot()
        results.append(result)
    return results


def _topics(meeting: Meeting) -> list[tuple[str, list[PastItem]]]:
    """회의의 주제마다 그 주제의 항목입니다. 요약 섹션이 없으면 회의 전체를 한 주제로 봅니다."""
    items = {i.id: i for i in past_items(meeting.inputs, meeting.date)}
    if not meeting.sections:
        return [(meeting.title, list(items.values()))]
    return [(s.title, [items[m] for m in s.members if m in items]) for s in meeting.sections]


async def _attach_topics(
    model: BaseChatModel,
    meeting: Meeting,
    structure: Any,
    result: MeetingResult,
    gate: asyncio.Semaphore,
) -> None:
    """CS: 이번 회의 주제를 줄기에 한 번에 붙입니다. 항목 연결이 닿은 줄기를 단서로 함께 줍니다."""
    topics = _topics(meeting)
    if not structure.threads:
        for title, items in topics:
            structure.attach(meeting.inputs.meeting_id, meeting.date, title, items, None, "새 줄기")
        return
    lines, labels = structure.render(limit=5)
    back = {tid: lab for lab, tid in labels.items()}
    touched: dict[str, set[str]] = {}
    for link in result.links:
        tid = structure.item_thread.get(link.past.id)
        if link.kept and tid in back:
            touched.setdefault(link.proposal_id, set()).add(back[tid])
    tlabels = {f"T{i}": t for i, t in enumerate(topics, start=1)}
    human = ["[줄기]", *lines, "", "[이번 회의 주제]"]
    for lab, (title, items) in tlabels.items():
        hint = sorted({j for i in items for j in touched.get(i.id, ())})
        human.append(f"{lab} 「{title}」 항목: {'; '.join(i.content for i in items[:5])}")
        if hint:
            human.append(f"   항목 연결이 닿은 줄기: {', '.join(hint)}")
    schema = {
        "type": "object",
        "properties": {
            "topics": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "t": {"type": "string", "enum": list(tlabels)},
                        "reason": {"type": "string"},
                        "thread": {"type": "string", "enum": [*labels, _NONE]},
                        "relation": {
                            "type": "string",
                            "enum": ["같은 주제", "하위", "상위", "새 줄기"],
                        },
                    },
                    "required": ["t", "reason", "thread", "relation"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["topics"],
        "additionalProperties": False,
    }
    raw = await _call(
        model, _prompt("thread-attach.md"), "\n".join(human), "ThreadAttach", schema, gate, result
    )
    chosen = {t["t"]: t for t in (raw or {}).get("topics", [])}
    for lab, (title, items) in tlabels.items():
        got = chosen.get(lab, {})
        thread = labels.get(got.get("thread", _NONE))
        relation = got.get("relation", "새 줄기") if thread else "새 줄기"
        tid = structure.attach(
            meeting.inputs.meeting_id, meeting.date, title, items, thread, relation
        )
        result.attach.append(
            {"topic": title, "thread": tid, "relation": relation, "reason": got.get("reason", "")}
        )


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
    rank = (
        rank_candidates_rrf
        if os.environ.get("MEETING_LINKS_RETRIEVAL") == "rrf"
        else rank_candidates
    )
    ranked = [(p, rank(p, pool, _CANDIDATES_PER_PROPOSAL)) for p in targets]
    ranked = [(p, c) for p, c in ranked if c]
    if not ranked:
        return result
    extra = bool(_features() & {"b1", "b2"})
    candidate_cap, verify_cap = (8, 4) if extra else (_MAX_CANDIDATE_CALLS, _MAX_VERIFY_CALLS)
    if "cs" in _features():
        # CS 의 주제 붙이기 1회가 회의당 상한 15 안에 들도록 후보 호출을 하나 줄입니다
        candidate_cap -= 1
    special: list[Link] = []
    if "b1" in _features():
        special += await _conflict_check(model, meeting, targets, pool, by_id, gate, result)
    if "b2" in _features():
        special += await _open_tasks(model, meeting, pool, by_id, gate, result)
    size = max(12, math.ceil(len(ranked) / candidate_cap))
    chunks = [ranked[i : i + size] for i in range(0, len(ranked), size)]
    hypotheses: list[tuple[Any, PastItem, str, str]] = []
    for found in await asyncio.gather(
        *(_candidates(model, meeting, c, prompts[0], gate, result) for c in chunks)
    ):
        hypotheses.extend(found)
    if not hypotheses:
        result.links.extend(special)
        return result
    size = max(10, math.ceil(len(hypotheses) / verify_cap))
    if "sv" in _features():
        # SV: 닫음·바꿈(강한 관계) 가설만 더 강한 모델이 검증합니다. 나머지는 운영 모델 그대로
        strong = [h for h in hypotheses if h[2] in _STRONG_FATES]
        weak = [h for h in hypotheses if h[2] not in _STRONG_FATES]
        jobs = [(_strong_verifier(), strong[i : i + size]) for i in range(0, len(strong), size)]
        jobs += [(model, weak[i : i + size]) for i in range(0, len(weak), size)]
    elif "se" in _features() and getattr(model, "_effort", "") == "low":
        # SE: 닫음·바꿈 가설만 같은 운영 모델의 추론 강도를 올려 검증합니다. teacher 는 그대로 둡니다
        strong = [h for h in hypotheses if h[2] in _STRONG_FATES]
        weak = [h for h in hypotheses if h[2] not in _STRONG_FATES]
        deeper = _deeper(model)
        jobs = [(deeper, strong[i : i + size]) for i in range(0, len(strong), size)]
        jobs += [(model, weak[i : i + size]) for i in range(0, len(weak), size)]
    else:
        jobs = [(model, hypotheses[i : i + size]) for i in range(0, len(hypotheses), size)]
    for links in await asyncio.gather(
        *(_verify(m, meeting, b, by_id, prompts[1], gate, result) for m, b in jobs)
    ):
        result.links.extend(links)
    result.links[:] = _merge(special, result.links)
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
                        # PE: 칸 순서가 판단 순서입니다(이유 → 대상 → 지난 항목의 지금 상태 → 관계)
                        **({"reason": {"type": "string"}} if "pe" in _features() else {}),
                        "c": {"type": "string", "enum": [*clabels, _NONE]},
                        **(
                            {"state": {"type": "string", "enum": [*_STATES, _NONE]}}
                            if "pe" in _features()
                            else {"reason": {"type": "string"}}
                        ),
                        "fate": {"type": "string", "enum": list(FATES)},
                    },
                    "required": ["p", "reason", "c", "state", "fate"]
                    if "pe" in _features()
                    else ["p", "c", "reason", "fate"],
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
        lines.append(f"  이번 명제 ({p.kind}) {p.content}{_agenda_of(meeting, p.id)}")
        lines += [f"    근거 {s}" for s in _evidence(meeting, p.sequences)]
        lines.append(
            f"  지난 항목 ({past.kind}, {past.meeting_date}) {past.content}{_agenda_of(by_id[past.meeting_id], past.id)}"
        )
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
                        **({"evidence": {"type": "string"}} if "v3" in _features() else {}),
                        # RF: 이유를 먼저 써서 답이 따져 본 결론을 따르게 합니다
                        **({"reason": {"type": "string"}} if _reason_first() else {}),
                        **dict.fromkeys(_questions(), answer),
                        **(
                            {"this_target": {"type": "string"}, "past_target": {"type": "string"}}
                            if "v2" in _features()
                            else {}
                        ),
                        **({} if _reason_first() else {"reason": {"type": "string"}}),
                    },
                    "required": [
                        "h",
                        *(("evidence",) if "v3" in _features() else ()),
                        *(("reason",) if _reason_first() else ()),
                        *_questions(),
                        *(("this_target", "past_target") if "v2" in _features() else ()),
                        *(() if _reason_first() else ("reason",)),
                    ],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["answers"],
        "additionalProperties": False,
    }
    if "v1" in _features():
        prompt += _V1_QUESTIONS
    if "v2" in _features():
        prompt += _V2_TARGETS
    if "rv" in _features():
        prompt += _RV_QUESTION
    if "cd" in _features():
        prompt = prompt.replace(_CLOSED_LINE, _CLOSED_CD)
    if "td" in _features():
        prompt = prompt.replace(_TEAM_LINE, _TEAM_TD)
    if "nt" in _features():
        prompt += _NT_QUESTION
    if "rf" in _features():
        prompt += _RF_QUESTION
    raw = await _call(model, prompt, "\n".join(lines), "Verification", schema, gate, result)
    answered = {a["h"]: a for a in (raw or {}).get("answers", [])}
    links = []
    for lab, (p, past, fate, reason) in hlabels.items():
        got = answered.get(lab, {})
        answers = {q: got.get(q, "모름") for q in _questions()}
        if "v2" in _features() and answers.get("same_target") == "예" and not _same_object(got):
            answers["same_target"] = "아니오"
        if "v1" in _features():
            fate = _derive_fate(fate, p.kind, past.kind, answers)
        if "pr" in _features():
            fate = _promote_closure(fate, p.kind, past.kind, answers)
        if "kc" in _features():
            fate = _settle_by_kind(fate, past.kind)
        if "dg" in _features() and fate == "완료" and past.kind == "DECISION":
            # 결정은 구현돼도 계속 유효하므로 닫지 않고 이어짐(승계)으로 둡니다(10-10 사용자 정의)
            fate = "승계"
        if "v3" in _features() and "nodemote" not in _features():
            fate = _demote_unproven(fate, answers)
        if "rd" in _features() and fate == "대체" and answers.get("past_invalid") != "예":
            # RD: 지난 항목이 무효가 아니면 대체가 아니라 같은 일을 바꿔 가는 보강입니다. 연결은 남깁니다
            fate = "보강"
        if "r3" in _features() and fate in ("대체", "취소") and p.kind == "STATUS_REPORT":
            # R3: 진행 보고는 결정을 바꾸지 못합니다. 바꿈은 팀이 정하는 말에서만 나옵니다
            fate = "새항목"
        blocked = (
            ("kind",)
            if fate == "새항목"
            else tuple(q for q in _required(fate) if answers[q] != "예")
        )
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
    if "a2" in _features() and sequences:
        # 근거 앞뒤 한 줄씩을 붙여 같은 사건인지 가릴 맥락을 줍니다
        order = sorted(text)
        index = {s: i for i, s in enumerate(order)}
        first, last = sequences[0], list(sequences)[:_EVIDENCE_LINES][-1]
        around = [order[index[first] - 1]] if first in index and index[first] > 0 else []
        after = [order[index[last] + 1]] if last in index and index[last] + 1 < len(order) else []
        sequences = [*around, *list(sequences)[:_EVIDENCE_LINES], *after]
        return [
            f"#{s} {text[s].speaker or '?'}: {text[s].text[:_LINE_CHARS]}"
            for s in sequences
            if s in text
        ]
    return [
        f"#{s} {text[s].speaker or '?'}: {text[s].text[:_LINE_CHARS]}"
        for s in list(sequences)[:_EVIDENCE_LINES]
        if s in text
    ]


def _features() -> frozenset[str]:
    """실험 스위치입니다. `MEETING_LINKS_FEATURES=b1,b2,a2` 처럼 켭니다."""
    return frozenset(f for f in os.environ.get("MEETING_LINKS_FEATURES", "").split(",") if f)


def _agenda_of(meeting: Meeting, proposal_id: str) -> str:
    if "a2" not in _features():
        return ""
    for section in meeting.sections:
        if proposal_id in section.members:
            return f" [안건: {section.title}]"
    return ""


def _merge(special: Sequence[Link], verified: Sequence[Link]) -> list[Link]:
    """전용 검사의 판정을 앞에 둡니다. 같은 쌍은 한 번만, 낸 것이 버린 것보다 앞섭니다."""
    merged: dict[tuple[str, str], Link] = {}
    for link in [*special, *verified]:
        key = (link.proposal_id, link.past.id)
        if key not in merged or (link.kept and not merged[key].kept):
            merged[key] = link
    return list(merged.values())


_DECISIONS = ("DECISION", "ACTION_ITEM")


async def _conflict_check(
    model: BaseChatModel,
    meeting: Meeting,
    targets: Sequence[Any],
    pool: Sequence[PastItem],
    by_id: Mapping[str, Meeting],
    gate: asyncio.Semaphore,
    result: MeetingResult,
) -> list[Link]:
    """B1: 새 결정·할 일마다 지난 결정·할 일 가까운 셋과 직접 맞댑니다. 후보 단계 결과와 무관합니다."""
    past_pool = [item for item in pool if item.kind in _DECISIONS]
    pairs = [
        (p, c)
        for p in targets
        if p.kind in _DECISIONS
        for c in rank_candidates_rrf(p, past_pool, 3)
    ]
    if not pairs:
        return []
    size = max(10, math.ceil(len(pairs) / 2))
    links: list[Link] = []
    for start in range(0, len(pairs), size):
        batch = pairs[start : start + size]
        labels = {f"K{i}": pair for i, pair in enumerate(batch, start=1)}
        lines = []
        for lab, (p, past) in labels.items():
            lines.append(f"{lab} 이번 ({p.kind}) {p.content}")
            lines += [f"    근거 {s}" for s in _evidence(meeting, p.sequences)]
            lines.append(f"   지난 ({past.kind}, {past.meeting_date}) {past.content}")
            lines += [f"    근거 {s}" for s in _evidence(by_id[past.meeting_id], past.sequences)]
        answer = {"type": "string", "enum": list(_ANSWERS)}
        questions = ("same_target", "different_outcome", "team_decided")
        schema = {
            "type": "object",
            "properties": {
                "answers": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "k": {"type": "string", "enum": list(labels)},
                            **{q: answer for q in questions},
                            "fate": {"type": "string", "enum": ["대체", "취소", "없음"]},
                            "reason": {"type": "string"},
                        },
                        "required": ["k", *questions, "fate", "reason"],
                        "additionalProperties": False,
                    },
                }
            },
            "required": ["answers"],
            "additionalProperties": False,
        }
        raw = await _call(
            model, _prompt("conflict.md"), "\n".join(lines), "Conflicts", schema, gate, result
        )
        for got in (raw or {}).get("answers", []):
            if got["k"] not in labels or got["fate"] == "없음":
                continue
            p, past = labels[got["k"]]
            fate = "대체" if got["fate"] == "대체" and past.kind == "DECISION" else "취소"
            answers = {q: got[q] for q in questions}
            blocked = tuple(q for q in questions if answers[q] != "예")
            links.append(
                Link(
                    meeting.inputs.meeting_id,
                    p.id,
                    p.kind,
                    p.content,
                    p.sequences,
                    past,
                    fate,
                    got["reason"],
                    answers,
                    not blocked,
                    blocked,
                )
            )
    return links


async def _open_tasks(
    model: BaseChatModel,
    meeting: Meeting,
    pool: Sequence[PastItem],
    by_id: Mapping[str, Meeting],
    gate: asyncio.Semaphore,
    result: MeetingResult,
) -> list[Link]:
    """B2: 검색 없이 앞선 회의의 할 일 전부를 이번 회의 항목과 대조합니다(최근 두 회의, 상한 30)."""
    dates = sorted({item.meeting_date for item in pool}, reverse=True)[:2]
    tasks = [item for item in pool if item.kind == "ACTION_ITEM" and item.meeting_date in dates][
        :30
    ]
    here = [
        p
        for p in meeting.inputs.proposals
        if p.kind in {"STATUS_REPORT", "DECISION", "ACTION_ITEM", "ISSUE"}
    ][:40]
    if not tasks or not here:
        return []
    tlabels = {f"T{i}": t for i, t in enumerate(tasks, start=1)}
    plabels = {f"P{i}": p for i, p in enumerate(here, start=1)}
    lines = ["[지난 회의 할 일]"]
    for lab, task in tlabels.items():
        lines.append(f"{lab} ({task.meeting_date}) {task.content}")
    lines.append("\n[이번 회의 항목]")
    for lab, p in plabels.items():
        lines.append(f"{lab} ({p.kind}) {p.content}")
        lines += [f"    근거 {s}" for s in _evidence(meeting, p.sequences)[:2]]
    answer = {"type": "string", "enum": list(_ANSWERS)}
    questions = ("same_target", "closed", "team_decided")
    schema = {
        "type": "object",
        "properties": {
            "tasks": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "t": {"type": "string", "enum": list(tlabels)},
                        "fate": {"type": "string", "enum": ["완료", "취소", "승계", "언급 없음"]},
                        "p": {"type": "string", "enum": [*plabels, _NONE]},
                        **{q: answer for q in questions},
                        "reason": {"type": "string"},
                    },
                    "required": ["t", "fate", "p", *questions, "reason"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["tasks"],
        "additionalProperties": False,
    }
    raw = await _call(
        model, _prompt("open-tasks.md"), "\n".join(lines), "OpenTasks", schema, gate, result
    )
    need = {
        "완료": ("same_target", "closed"),
        "취소": ("same_target", "closed", "team_decided"),
        "승계": ("same_target",),
    }
    links = []
    for got in (raw or {}).get("tasks", []):
        task, p = tlabels.get(got["t"]), plabels.get(got["p"])
        if task is None or p is None or got["fate"] not in need:
            continue
        answers = {q: got[q] for q in questions}
        blocked = tuple(q for q in need[got["fate"]] if answers[q] != "예")
        links.append(
            Link(
                meeting.inputs.meeting_id,
                p.id,
                p.kind,
                p.content,
                p.sequences,
                task,
                got["fate"],
                got["reason"],
                answers,
                not blocked,
                blocked,
            )
        )
    return links


def _prompt(name: str) -> str:
    return (_PROMPTS / name).read_text("utf-8")


_V1_QUESTIONS = """
- answers_past: 이번 항목이 지난 질문·이슈에 대한 답이나 해결책을 내놓는가. 다시 묻거나 검토하자는 말이면 아니오.
- whole_scope: 이번 항목이 지난 항목 전체를 바꾸거나 없애는가. 일부 범위·세부만 바꾸거나 좁히면 아니오.
"""


def _questions() -> tuple[str, ...]:
    extra = ("answers_past", "whole_scope") if "v1" in _features() else ()
    rv = ("past_invalid",) if _features() & {"rv", "v3"} else ()
    nt = ("names_target",) if "nt" in _features() else ()
    rf = ("holds",) if _reason_first() else ()
    return (*_QUESTIONS, *extra, *rv, *nt, *rf)


_STATES = ("닫음", "바꿈", "이어짐")


def _reason_first() -> bool:
    """RF·PE: 검증이 이유를 먼저 쓰고 holds 로 가설을 확인합니다. PE 는 프롬프트가 그 절차를 직접 적습니다."""
    return bool(_features() & {"rf", "pe"})


_RF_QUESTION = """
먼저 reason 에 두 항목의 근거와 가설 관계를 따져 쓰고, 그 결론에 맞게 질문에 답합니다.
- holds: 따져 본 결과 가설 관계가 맞는가. 다른 관계가 맞거나 이을 것이 아니면 아니오.
"""


_CLOSED_LINE = "- closed: 이번 근거 발화가 지난 질문·이슈·할 일이 끝났다고 말하는가(답이 나옴·결정함·완료함·종료함). 방안을 내놓거나 앞으로 하자는 말뿐이면 아니오."
_CLOSED_CD = "- closed: 이번 근거 발화로 지난 항목이 끝났는가. 질문·이슈는 팀이 답이나 해결 방안을 정하면 끝난 것이고, 할 일은 마쳤다고 말하면 끝난 것입니다. 방안을 제안·검토만 하거나 아직 진행 중이면 아니오."
"""CD: 질문·이슈의 「끝남」은 해결 방안을 정한 것입니다. 옛 문장은 「결정함」과 「방안을 내놓음」이 부딪쳤습니다."""
_TEAM_LINE = "- team_decided: 이번 근거 발화에서 그 결정·취소를 회의 참석 팀이 스스로 정했는가. 외부인·조언자의 권고, 한 사람의 제안이나 의견, 검토하자는 말이면 아니오."
_TEAM_TD = "- team_decided: 이번 근거 발화에서 그 결정·취소를 회의 참석 팀이 스스로 정했는가. 참석자가 「~로 하죠」「~하지 맙시다」처럼 정하는 말을 하고 이의가 없으면 예입니다. 외부인·조언자의 권고, 「~하면 어떨까요」 같은 제안, 검토하자는 말이면 아니오."
"""TD: 회의에서 결정은 한 사람의 정하는 말로 나옵니다. 옛 문장은 그것을 「한 사람의 제안」으로 읽게 했습니다."""

_STRONG_PROOF = ("대체", "취소", "완료", "해결")


def _demote_unproven(fate: str, answers: Mapping[str, str]) -> str:
    """V3: 닫음·바꿈의 조건이 서지 않으면 버리지 않고 이어짐으로 낮춥니다.

    닫음·바꿈은 틀리면 사용자가 일을 멈추거나 바꾸므로 근거가 말할 때만 냅니다. 같은 대상이면 연결 자체는
    맞을 수 있으니, 상태를 바꿨으면 보강, 아니면 재언급으로 남겨 보강·재언급의 조건을 다시 받게 합니다.
    """
    if fate not in _STRONG_PROOF or all(answers.get(q) == "예" for q in _required(fate)):
        return fate
    if answers.get("same_target") != "예":
        return fate
    return "보강" if answers.get("state_changed") == "예" else "재언급"


_NT_QUESTION = """
- names_target: 이번 명제와 그 근거 발화만 읽어도 무엇이 끝났거나 답이 났는지 그 대상을 알 수 있는가. 「모두 반영됐다」·「목표를 달성했다」처럼 대상을 말하지 않거나, 지난 항목과 다른 것의 결과를 말하면 아니오.
"""


_RV_QUESTION = """
- past_invalid: 이번 근거 발화 때문에 지난 항목을 더 이상 그대로 따를 수 없게 되었는가(둘을 함께 지킬 수 없음). 지난 항목을 구체화·보완·실행하거나, 지난 질문·이슈에 답한 것이면 아니오.
"""


def _required(fate: str) -> tuple[str, ...]:
    """RV: 대체는 지난 항목이 무효가 되었을 때만입니다. 보완·실행·답은 대체가 아닙니다."""
    if _features() & {"rv", "v3"} and fate == "대체":
        return (*REQUIRED[fate], "past_invalid")
    if _reason_first():
        return (*REQUIRED[fate], "holds")
    if "nt" in _features() and fate in ("완료", "해결"):
        # NT: 닫음은 이번 쪽이 끝낸 대상을 스스로 말할 때만입니다
        return (*REQUIRED[fate], "names_target")
    return REQUIRED[fate]


def _derive_fate(hypothesis: str, kind: str, past_kind: str, a: Mapping[str, str]) -> str:
    """V1: 관계를 모델 라벨이 아니라 조건 답과 두 항목의 종류로 정합니다."""
    yes = {q for q, v in a.items() if v == "예"}
    if "same_target" not in yes:
        return hypothesis
    if past_kind in {"QUESTION", "ISSUE"} and {"answers_past", "closed"} <= yes:
        return "해결"
    if past_kind == "ACTION_ITEM" and "closed" in yes:
        return "취소" if hypothesis == "취소" else "완료"
    if "v11" in _features() and past_kind == "ACTION_ITEM" and "answers_past" in yes:
        # V1.1: 알아보는 할 일은 답·결과가 나오면 끝난 것입니다
        return "완료"
    if past_kind == "DECISION" and {"team_decided", "state_changed"} <= yes:
        if "whole_scope" in yes:
            return "취소" if hypothesis == "취소" else "대체"
        return "보강"
    if hypothesis in {"대체", "취소"} and "whole_scope" not in yes:
        return "보강"
    if hypothesis in {"완료", "해결"} and "closed" not in yes:
        return "보강" if "state_changed" in yes else "재언급"
    if "v11" in _features() and hypothesis == "대체" and past_kind != "DECISION":
        # V1.1: 대체는 지난 결정에만 붙는 관계입니다
        return "보강"
    return hypothesis


_V2_TARGETS = """
- this_target · past_target: 각 항목이 무엇에 대한 것인지 대상을 짧은 명사구로 적습니다(예: 「목록 정렬 순서」). 기능·화면·영역 이름보다 한 단계 구체적으로 적습니다.
"""
_SAME_OBJECT_COSINE = 0.86
"""V2: 두 대상 명사구가 이 아래면 같은 대상으로 보지 않습니다. 결과를 보기 전에 정한 값입니다(e5 는 무관한 구도 0.7~0.8)."""


def _same_object(got: Mapping[str, Any]) -> bool:
    from benchmarks.meeting_links.retrieval import _embed

    a, b = str(got.get("this_target", "")).strip(), str(got.get("past_target", "")).strip()
    if not a or not b:
        return True
    vectors = _embed((f"query: {a}", f"query: {b}"))
    return float(vectors[0] @ vectors[1]) >= _SAME_OBJECT_COSINE


_STRONG_FATES = frozenset({"대체", "취소", "완료", "해결"})


def _deeper(model: BaseChatModel) -> BaseChatModel:
    """SE: 같은 모델에 추론 강도만 올린 검증기입니다. 강도는 `MEETING_LINKS_STRONG_EFFORT`(기본 medium)."""
    name = model._model_name  # type: ignore[attr-defined]
    return _deeper_for(name, hasattr(model, "_client"))


@functools.lru_cache(maxsize=4)
def _deeper_for(name: str, openrouter: bool) -> BaseChatModel:
    # 호출마다 만들면 Codex 앱 서버가 닫히지 않고 쌓여 메모리를 다 씁니다(10-10 OOM)
    from benchmarks.meeting_links.codex import CodexRegistry
    from benchmarks.meeting_links.openrouter import OpenRouterRegistry

    effort = os.environ.get("MEETING_LINKS_STRONG_EFFORT", "medium")
    registry = OpenRouterRegistry if openrouter else CodexRegistry
    return registry(name, effort).chat_model(None)  # type: ignore[return-value]


@functools.lru_cache(maxsize=1)
def _strong_verifier() -> BaseChatModel:
    from benchmarks.meeting_links.codex import CodexRegistry

    return CodexRegistry("gpt-6-sol", "medium").chat_model(None)


_CLOSES = {"ACTION_ITEM": "완료", "QUESTION": "해결"}
_CLOSE_KEYS = ("same_target", "same_event", "closed")


def _promote_closure(fate: str, kind: str, past_kind: str, a: Mapping[str, str]) -> str:
    """진행 보고가 지난 할 일·질문을 끝냈다고 검증이 답하면 약한 관계를 완료·해결로 올립니다.

    결정은 다시 말해도 끝나지 않으므로 올리지 않습니다 — 결정·이슈까지 올리면 맞게 되는 것보다
    틀리게 되는 것이 많았습니다(10-07 저널).
    """
    if fate in REQUIRED and fate not in ("대체", "취소", "완료", "해결"):
        if (
            kind == "STATUS_REPORT"
            and past_kind in _CLOSES
            and all(a.get(q) == "예" for q in _CLOSE_KEYS)
        ):
            return _CLOSES[past_kind]
    return fate


def _settle_by_kind(fate: str, past_kind: str) -> str:
    """질문·이슈는 바뀌는 것이 아니라 답이 나는 것이므로, 그 위의 대체를 해결로 읽습니다."""
    if fate == "대체" and past_kind in ("QUESTION", "ISSUE"):
        return "해결"
    return fate
