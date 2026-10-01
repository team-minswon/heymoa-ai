"""안건 요약 호출 하나의 출력을 명제로 되돌리고 사용자에게 보일 말로 다듬습니다.

모델 번호가 입력 범위 밖이면 `ReferenceRangeError`, 문장이 비었으면 `ValueError` 로 그 단위를 실패시켜
실행기가 사유를 가르게 합니다. 실패한 해석은 명제를 발화 순으로 늘어놓은 대체 결과로 채웁니다.
"""

import re
from dataclasses import dataclass

from heymoa.application.dto.meeting_analysis.agenda import (
    AgendaDraft,
    AgendaReadingInput,
    DecisionSynthesisInput,
    NumberedSentenceDraft,
)
from heymoa.application.dto.meeting_analysis.input import (
    MeetingInput,
    MeetingProposal,
    ProposalReference,
)
from heymoa.application.dto.meeting_analysis.summary import SummarySentence
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.meeting_analysis import AgendaSummaryGenerator
from heymoa.application.services.meeting_agendas import Agendas, AgendaUnit
from heymoa.application.services.meeting_units import ReferenceRangeError

__all__ = [
    "AgendaReading",
    "LeadSynthesis",
    "display_text",
    "fallback_reading",
    "read_unit",
    "segment_proposals",
    "synthesize_lead",
]

_PLACEHOLDER_SUBJECT = re.compile(r"(?<![가-힣])(?:발화자|화자|상대방)(?:께서|이|가|은|는|도)?\s+")
_INTERNAL_TERMS = {"묶음": "안건", "명제": "논의"}
"""받침이 같은 말로 바꿔 뒤따르는 조사가 그대로 맞게 합니다."""


# 아래 두 타입은 해석·종합 호출을 되돌린 결과 모양이라 함께 둡니다.
@dataclass(frozen=True, slots=True)
class AgendaReading:
    title: str | None
    """모델이 지은 제목입니다. 대체 결과면 None 입니다."""
    description: tuple[SummarySentence, ...]
    conclusions: tuple[SummarySentence, ...]
    open_items: tuple[SummarySentence, ...]

    @property
    def sentences(self) -> tuple[SummarySentence, ...]:
        return (*self.description, *self.conclusions, *self.open_items)


@dataclass(frozen=True, slots=True)
class LeadSynthesis:
    headline: str
    decisions: tuple[SummarySentence, ...]


async def segment_proposals(
    generator: AgendaSummaryGenerator, ordered: tuple[MeetingProposal, ...], run_id: Tsid
) -> tuple[AgendaDraft, ...]:
    """안건이 시작하는 번호와 제목을 받습니다. 빈 경계와 범위 밖 번호는 거절합니다."""
    drafts = await generator.segment_agendas(ordered, run_id)
    if not drafts:
        raise ValueError("안건 경계가 비었습니다")
    if any(not 1 <= d.start <= len(ordered) for d in drafts):
        raise ReferenceRangeError("안건 경계가 입력에 없는 명제 번호를 가리킵니다")
    return drafts


async def read_unit(
    generator: AgendaSummaryGenerator,
    inputs: MeetingInput,
    agendas: Agendas,
    proposals: dict[ProposalReference, MeetingProposal],
    unit: AgendaUnit,
    run_id: Tsid,
) -> AgendaReading:
    """처리 단위 하나를 해석합니다. 관계는 두 끝이 그 단위 안에 있는 것만 싣습니다."""
    refs = unit.proposals
    inside = set(refs)
    cluster = agendas.clustering.clusters[unit.agenda - 1]
    relations = tuple(r for r in cluster.relations if r.source in inside and r.target in inside)
    reading_input = AgendaReadingInput(inputs, tuple(proposals[r] for r in refs), relations)
    draft = await generator.read_agenda(reading_input, run_id)
    reading = AgendaReading(
        display_text(draft.title) or None,
        _resolve(draft.description, refs),
        _resolve(draft.conclusions, refs),
        _resolve(draft.open_items, refs),
    )
    if not reading.sentences:
        raise ValueError("안건 해석에 문장이 없습니다")
    return reading


def fallback_reading(
    proposals: dict[ProposalReference, MeetingProposal], unit: AgendaUnit
) -> AgendaReading:
    """명제를 발화 순으로 늘어놓습니다."""
    listed = tuple(SummarySentence(proposals[r].content, (r,), ()) for r in unit.proposals)
    return AgendaReading(None, listed, (), ())


async def synthesize_lead(
    generator: AgendaSummaryGenerator,
    candidates: tuple[MeetingProposal, ...],
    conclusions: tuple[SummarySentence, ...],
    run_id: Tsid,
) -> LeadSynthesis:
    """도입 후보에서 회의 제목과 최종 결정을 받습니다. 근거는 후보 명제로 되돌립니다."""
    draft = await generator.synthesize_decisions(
        DecisionSynthesisInput(candidates, conclusions), run_id
    )
    refs = tuple(p.reference for p in candidates)
    return LeadSynthesis(display_text(draft.headline), _resolve(draft.decisions, refs))


def _resolve(
    drafts: tuple[NumberedSentenceDraft, ...], refs: tuple[ProposalReference, ...]
) -> tuple[SummarySentence, ...]:
    """모델 번호를 명제로 되돌립니다. 문장이 비었거나 근거가 없으면 `SummarySentence` 가 거절합니다."""
    if any(not 1 <= n <= len(refs) for d in drafts for n in d.proposals):
        raise ReferenceRangeError("모델 출력이 입력에 없는 명제 번호를 가리킵니다")
    return tuple(
        SummarySentence(display_text(d.text), tuple(refs[n - 1] for n in d.proposals), ())
        for d in drafts
    )


def display_text(text: str) -> str:
    """사용자에게 보이는 글에서 대체 주어를 지우고 내부 용어를 사용자 말로 바꿉니다."""
    shown = _PLACEHOLDER_SUBJECT.sub("", text)
    for term, word in _INTERNAL_TERMS.items():
        shown = shown.replace(term, word)
    return " ".join(shown.split())
