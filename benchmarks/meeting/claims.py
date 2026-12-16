"""회의 뒤 분석 기록 줄을 주장 단위 판정의 입력으로 풉니다.

근거는 회의 끝까지의 전사이고 근거 번호는 발화 sequence 입니다. 산출이 인용한 발화 id 와 산출이 참조한 명제의 인용
발화를 그 번호로 바꿉니다. 회의 → 프로젝트 관계도 같은 전사를 쓰므로 `MeetingTranscript` 를 가져갑니다.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from benchmarks.datasets.references import References
from benchmarks.experiment.definition import Workflow
from benchmarks.experiment.recording import Row
from benchmarks.grading.claims.model_io.inputs import (
    EvidenceScope,
    Numbered,
    Proposition,
    SourceText,
    Span,
    Statements,
    SummaryLoss,
)
from benchmarks.grading.subjects import PROPOSAL_KIND_LABELS
from benchmarks.meeting.cases import MeetingCase
from benchmarks.meeting.outputs import section_sentences
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto, MeetingProposalDto
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion

__all__ = [
    "REFERENCE_POINT",
    "MeetingTranscript",
    "summary_loss",
    "summary_statements",
]

REFERENCE_POINT = "회의 끝"
"""회의 뒤 분석 산출을 판정하는 기준 시점입니다(`judge-prompt-principles.md` 「근거 범위와 기준 시점」)."""

_UNKNOWN_SPEAKER = "화자 미상"
"""화자가 없는 발화의 근거 머리입니다. 한국어 판정만 하는 자리(프로젝트 관계·요약 손실)가 씁니다."""

type _Json = dict[str, Any]


@dataclass(frozen=True, slots=True)
class MeetingTranscript:
    """회의 입력의 전사를 근거 조각으로, 발화·명제 id 를 근거 번호로 바꾸는 표입니다."""

    evidence: tuple[Numbered, ...]
    scope: EvidenceScope
    sequences: dict[str, int]
    proposals: dict[str, MeetingProposalDto]

    @classmethod
    def of(
        cls, inputs: MeetingInputDto, *, unknown_speaker: str = _UNKNOWN_SPEAKER
    ) -> "MeetingTranscript":
        lines = sorted(inputs.utterances, key=lambda line: line.sequence)
        evidence = tuple(
            Numbered(line.sequence, f"{line.speaker_id or unknown_speaker}: {line.text}")
            for line in lines
        )
        span = Span(lines[0].sequence, lines[-1].sequence) if lines else None
        return cls(
            evidence,
            EvidenceScope(span, span),
            {line.id.to_string(): line.sequence for line in lines},
            {item.reference.id.to_string(): item for item in inputs.proposals},
        )

    def numbers(self, utterance_ids: Iterable[str]) -> tuple[int, ...]:
        """발화 id 를 근거 번호로 바꿔 오름차순으로 냅니다. 입력 밖 id 는 뺍니다."""
        return tuple(
            sorted({self.sequences[each] for each in utterance_ids if each in self.sequences})
        )

    def cited_by(self, proposal_ids: Iterable[str]) -> tuple[int, ...]:
        """명제들이 인용한 발화의 근거 번호입니다."""
        return self.numbers(
            citation.segment_id.to_string()
            for proposal_id in proposal_ids
            if (found := self.proposals.get(proposal_id)) is not None
            for citation in found.citations
        )

    def proposition(self, proposal_id: str) -> Proposition | None:
        found = self.proposals.get(proposal_id)
        if found is None:
            return None
        closed = f" ({found.close_reason.value})" if found.close_reason else ""
        return Proposition(
            PROPOSAL_KIND_LABELS[found.kind],
            found.content,
            f"{found.status.value}{closed}",
            self.cited_by((proposal_id,)),
        )

    def to_statements(
        self,
        unit_id: str,
        sources: tuple[SourceText, ...],
        citations: Mapping[tuple[str, int], tuple[int, ...]],
    ) -> Statements:
        return Statements(
            unit_id, sources, Workflow.MEETING_SUMMARY, self.scope, self.evidence, citations
        )


def summary_statements(
    row: Row, case: MeetingCase, *, unknown_speaker: str = _UNKNOWN_SPEAKER
) -> tuple[Statements, ...]:
    """요약 하나가 판정 단위 하나입니다. 한 줄 요약·결정·안건마다 원천 하나이고 문장이 위치입니다."""
    transcript = MeetingTranscript.of(case.inputs, unknown_speaker=unknown_speaker)
    parts = _summary_parts(_result_of(row, AnalysisRegion.SUMMARY))
    if not parts:
        return ()
    sources = tuple(
        SourceText(source, tuple(Numbered(n, text) for n, (text, _) in enumerate(lines, 1)))
        for source, lines in parts
    )
    citations = {
        (source, n): transcript.cited_by(proposals)
        for source, lines in parts
        for n, (_, proposals) in enumerate(lines, 1)
    }
    return (transcript.to_statements("summary", sources, citations),)


def summary_loss(
    references: Mapping[str, References] | None,
    row: Row,
    case: MeetingCase,
    *,
    unknown_speaker: str = _UNKNOWN_SPEAKER,
) -> SummaryLoss:
    """기준 요약은 데이터셋 색인의 참조 절(`benchmarks.datasets.references`)입니다. 없으면 사유를 남깁니다."""
    parts = _summary_parts(_result_of(row, AnalysisRegion.SUMMARY))
    texts = [text for _, lines in parts for text, _ in lines]
    sentences = tuple(Numbered(n, text) for n, text in enumerate(texts, 1))
    if references is None:
        return SummaryLoss(
            None, sentences, "데이터셋 색인에 기준 요약(abstract·actions·decisions)이 없습니다"
        )
    found = references.get(row["case_id"])
    if found is None:
        return SummaryLoss(None, sentences, "이 회의의 기준 요약이 색인에 없습니다")
    sources = tuple(
        SourceText(section, tuple(Numbered(n, text) for n, text in enumerate(items, 1)))
        for section, items in found.items.items()
        if items
    )
    transcript = MeetingTranscript.of(case.inputs, unknown_speaker=unknown_speaker)
    reference = transcript.to_statements("reference", sources, {})
    proposal_evidence = frozenset(
        transcript.cited_by(proposal.reference.id.to_string() for proposal in case.inputs.proposals)
    )
    return SummaryLoss(reference, sentences, proposal_evidence=proposal_evidence)


def _summary_parts(result: _Json | None) -> list[tuple[str, list[tuple[str, tuple[str, ...]]]]]:
    """요약의 원천마다 문장과 그 문장이 참조한 명제 id 입니다. 한 줄 요약은 명제를 가리키지 않습니다."""
    if result is None:
        return []
    parts: list[tuple[str, list[tuple[str, tuple[str, ...]]]]] = []
    if headline := result.get("headline"):
        parts.append(("headline", [(headline, ())]))
    if abstract := result.get("abstract"):
        parts.append(("abstract", [(abstract, ())]))
    if decisions := result.get("decisions"):
        parts.append(("decisions", [_sentence_part(item) for item in decisions]))
    for section in result.get("sections", ()):
        lines = [_sentence_part(s) for s in section_sentences(section)]
        if summary := section.get("summary"):
            lines.insert(0, (summary, ()))
        if lines:
            parts.append((f"section-{section['ordinal']}", lines))
    return parts


def _sentence_part(sentence: _Json) -> tuple[str, tuple[str, ...]]:
    return sentence["text"], tuple(str(each["id"]) for each in sentence["proposals"])


def _result_of(row: Row, region: AnalysisRegion) -> _Json | None:
    found: _Json | None = row.get("regions", {}).get(region.value, {}).get("result")
    return found
