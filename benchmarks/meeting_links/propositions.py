"""M5. 이번 회의의 결정·할 일·질문 하나가 지난 회의 항목에 대해 어떤 운명인지 판정합니다.

명제마다 모델 호출 하나입니다. 이어진 지난 항목은 후보 번호만 enum 으로 받아, 입력에 없는 항목을
낼 길을 스키마가 막습니다. 근거 발화와 지난 항목의 날짜·발화 번호(시간 재료)는 모델이 아니라
코드가 복사합니다 — 모델이 틀릴 수 없는 자리에는 모델을 쓰지 않습니다.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from benchmarks.meeting_links.inputs import MeetingInputs, Proposal

__all__ = [
    "Fate",
    "PastItem",
    "PropositionFate",
    "fallback_fate",
    "DEFAULT_PROMPT",
    "DEFAULT_TARGET_KINDS",
    "is_target",
    "load_prompt",
    "new_fate",
    "past_items",
    "rank_candidates",
    "read_proposition",
    "render_proposition",
]

_PROMPTS = Path(__file__).parent / "prompts"
DEFAULT_PROMPT = "proposition-fate.md"
DEFAULT_TARGET_KINDS = ("DECISION", "ACTION_ITEM", "QUESTION", "STATUS_REPORT", "ISSUE")
_PAST_KINDS = frozenset({"DECISION", "ACTION_ITEM", "QUESTION", "ISSUE"})
_GRAM = 3
_NO_PAST = "없음"
"""이어진 지난 항목이 없다는 값입니다. null 을 섞은 enum 을 받지 않는 제공자가 있어 문자열로 둡니다."""


class Fate(StrEnum):
    CARRY = "승계"
    REPLACE = "대체"
    COMPLETE = "완료"
    CANCEL = "취소"
    ANSWER = "해결"
    REFINE = "보강"
    MENTION = "재언급"
    NEW = "새항목"
    UNDECIDED = "미판정"
    """모델 판정이 실패한 대체 결과입니다. 모델은 이 값을 고를 수 없습니다."""

    def closes_past(self) -> bool:
        """지난 항목을 끝내는 운명인가입니다. 회의 사이 선후가 여기서 나옵니다."""
        return self in {Fate.REPLACE, Fate.COMPLETE, Fate.CANCEL, Fate.ANSWER}

    def links_past(self) -> bool:
        return self not in {Fate.NEW, Fate.UNDECIDED}


_MODEL_FATES = tuple(fate.value for fate in Fate if fate is not Fate.UNDECIDED)


@dataclass(frozen=True, slots=True)
class PastItem:
    id: str
    meeting_id: str
    meeting_date: str
    kind: str
    content: str
    sequences: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class PropositionFate:
    proposal: str
    fate: Fate
    past: PastItem | None
    """이어진 지난 항목입니다. 운명이 지난 항목과 이어지지 않으면 `None` 입니다."""
    evidence: tuple[int, ...]
    """이번 명제가 인용한 발화 번호입니다. 코드가 복사합니다."""
    reason: str = ""
    adjusted: bool = False
    """모델 출력이 운명과 연결이 어긋나 코드가 맞춘 결과입니다."""

    @property
    def has_time_material(self) -> bool:
        """이어진 지난 항목의 날짜와 발화 번호가 다 있는가입니다."""
        return self.past is not None and bool(self.past.meeting_date and self.past.sequences)


def is_target(proposal: Proposal, kinds: Sequence[str] = DEFAULT_TARGET_KINDS) -> bool:
    return proposal.kind in kinds


def load_prompt(name: str = DEFAULT_PROMPT) -> str:
    """`prompts/` 안의 운명 판정 프롬프트입니다. 조건마다 다른 파일을 고릅니다."""
    return (_PROMPTS / name).read_text(encoding="utf-8")


def past_items(inputs: MeetingInputs, meeting_date: str) -> tuple[PastItem, ...]:
    """이 회의의 명제 중 다음 회의들의 후보가 될 것입니다. 회의 명제를 확정된 것으로 봅니다."""
    return tuple(
        PastItem(p.id, inputs.meeting_id, meeting_date, p.kind, p.content, p.sequences)
        for p in inputs.proposals
        if p.kind in _PAST_KINDS
    )


def rank_candidates(proposal: Proposal, pool: Iterable[PastItem], k: int) -> tuple[PastItem, ...]:
    """글자 3-gram Jaccard 로 겹치는 지난 항목 상위 `k` 개입니다. 겹침이 0 이면 뺍니다.

    같은 점수면 최근 회의를 앞에 둡니다. 시제품 검색이라 바꿔 끼울 수 있게 이 함수 하나로 둡니다.
    """
    grams = _grams(proposal.content)
    scored = [(_jaccard(grams, _grams(item.content)), item) for item in pool]
    kept = [pair for pair in scored if pair[0] > 0]
    kept.sort(key=lambda pair: (pair[1].meeting_date, pair[1].id), reverse=True)
    kept.sort(key=lambda pair: -pair[0])
    return tuple(item for _, item in kept[:k])


def render_proposition(
    inputs: MeetingInputs, proposal: Proposal, candidates: Sequence[PastItem]
) -> tuple[str, dict[str, PastItem]]:
    """모델 입력 글과 번호 → 후보 표를 만듭니다."""
    labels = {f"C{number}": item for number, item in enumerate(candidates, start=1)}
    text = {line.sequence: line for line in inputs.utterances}
    lines = ["[이번 회의 명제]", f"({proposal.kind}) {proposal.content}", "[근거 발화]"]
    lines += [
        f"#{s} {text[s].speaker or '?'}: {text[s].text}" for s in proposal.sequences if s in text
    ]
    lines.append("[지난 회의 항목]")
    lines += [
        f"{label} ({item.kind}, {item.meeting_date}) {item.content}"
        for label, item in labels.items()
    ]
    return "\n".join(lines), labels


async def read_proposition(
    model: BaseChatModel,
    inputs: MeetingInputs,
    proposal: Proposal,
    candidates: Sequence[PastItem],
    prompt: str,
) -> PropositionFate:
    """모델을 한 번 부릅니다. 실패는 호출자에게 그대로 올립니다 — 원인을 세는 것은 실행기입니다."""
    rendered, labels = render_proposition(inputs, proposal, candidates)
    runnable = model.with_structured_output(
        {"name": "PropositionFate", "schema": _schema(tuple(labels))}, method="json_schema"
    )
    raw = await runnable.ainvoke([SystemMessage(prompt), HumanMessage(rendered)])
    return _to_fate(proposal, raw, labels)  # type: ignore[arg-type]


def new_fate(proposal: Proposal) -> PropositionFate:
    """후보가 없어 모델을 부르지 않은 명제입니다."""
    return PropositionFate(proposal.id, Fate.NEW, None, proposal.sequences)


def fallback_fate(proposal: Proposal) -> PropositionFate:
    return PropositionFate(proposal.id, Fate.UNDECIDED, None, proposal.sequences)


def _schema(labels: tuple[str, ...]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "reason": {"type": "string"},
            "fate": {"type": "string", "enum": list(_MODEL_FATES)},
            "past": {"type": "string", "enum": [*labels, _NO_PAST]},
        },
        "required": ["reason", "fate", "past"],
        "additionalProperties": False,
    }


def _to_fate(
    proposal: Proposal, raw: dict[str, Any], labels: dict[str, PastItem]
) -> PropositionFate:
    """운명과 연결이 어긋나면 실패로 두지 않고 맞춥니다. 연결 없는 이어짐은 새항목입니다."""
    fate, past = Fate(raw["fate"]), labels.get(raw["past"])
    if fate.links_past() and past is None:
        return PropositionFate(proposal.id, Fate.NEW, None, proposal.sequences, raw["reason"], True)
    if not fate.links_past() and past is not None:
        return PropositionFate(proposal.id, fate, None, proposal.sequences, raw["reason"], True)
    return PropositionFate(proposal.id, fate, past, proposal.sequences, raw["reason"])


def _grams(text: str) -> frozenset[str]:
    folded = " ".join(text.lower().split())
    return frozenset(folded[i : i + _GRAM] for i in range(max(len(folded) - _GRAM + 1, 0)))


def _jaccard(left: frozenset[str], right: frozenset[str]) -> float:
    union = left | right
    return len(left & right) / len(union) if union else 0.0
