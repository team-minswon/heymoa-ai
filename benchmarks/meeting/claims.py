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
    RelationFamily,
    RelationInput,
    RelationUnit,
    SourceText,
    Span,
    Statements,
    SummaryLoss,
)
from benchmarks.grading.rule_checks import RuleCheck, Verdict
from benchmarks.grading.subjects import PROPOSAL_KIND_LABELS
from benchmarks.meeting.cases import MeetingCase
from benchmarks.meeting.checks import MeetingRule, check_outputs
from benchmarks.meeting.vocabulary import read_kind
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto, MeetingProposalDto
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion

__all__ = [
    "REFERENCE_POINT",
    "MeetingTranscript",
    "evaluation_statements",
    "relation_units",
    "summary_loss",
    "summary_statements",
]

REFERENCE_POINT = "회의 끝"
"""회의 뒤 분석 산출을 판정하는 기준 시점입니다(`judge-prompt-principles.md` 「근거 범위와 기준 시점」)."""

_PREFILTER = frozenset(
    {MeetingRule.KIND_ACCEPTS, MeetingRule.CITATIONS_IN_INPUT, MeetingRule.PROPOSED_HAS_CITATION}
)
"""관계를 판정자에게 보내기 전에 거르는 규칙입니다. 위반이 하나라도 있으면 보내지 않습니다."""

type _Json = dict[str, Any]


@dataclass(frozen=True, slots=True)
class MeetingTranscript:
    """회의 입력의 전사를 근거 조각으로, 발화·명제 id 를 근거 번호로 바꾸는 표입니다."""

    evidence: tuple[Numbered, ...]
    scope: EvidenceScope
    sequences: dict[str, int]
    proposals: dict[str, MeetingProposalDto]

    @classmethod
    def of(cls, inputs: MeetingInputDto) -> "MeetingTranscript":
        lines = sorted(inputs.utterances, key=lambda line: line.sequence)
        evidence = tuple(
            Numbered(line.sequence, f"{line.speaker_id or '화자 미상'}: {line.text}")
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


def summary_statements(row: Row, case: MeetingCase) -> tuple[Statements, ...]:
    """요약 하나가 판정 단위 하나입니다. 헤드라인·리드·단락마다 원천 하나이고 문장이 위치입니다."""
    transcript = MeetingTranscript.of(case.inputs)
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


def evaluation_statements(row: Row, case: MeetingCase) -> tuple[Statements, ...]:
    """평가 하나가 판정 단위 하나입니다. 관찰마다 원천 하나이고, 개선 제안은 사실 주장이 아니라 싣지 않습니다."""
    transcript = MeetingTranscript.of(case.inputs)
    observations = (_result_of(row, AnalysisRegion.EVALUATION) or {}).get("observations", [])
    if not observations:
        return ()
    sources = tuple(
        SourceText(f"observation-{n}", (Numbered(1, item["observation"]),))
        for n, item in enumerate(observations, 1)
    )
    citations = {
        (f"observation-{n}", 1): transcript.numbers(item["citations"])
        for n, item in enumerate(observations, 1)
    }
    return (transcript.to_statements("evaluation", sources, citations),)


def summary_loss(
    references: Mapping[str, References] | None, row: Row, case: MeetingCase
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
    reference = MeetingTranscript.of(case.inputs).to_statements("reference", sources, {})
    proposal_evidence = frozenset(
        MeetingTranscript.of(case.inputs).cited_by(
            proposal.reference.id.to_string() for proposal in case.inputs.proposals
        )
    )
    return SummaryLoss(reference, sentences, proposal_evidence=proposal_evidence)


def relation_units(row: Row, case: MeetingCase) -> tuple[RelationUnit, ...]:
    """회의 안 관계마다 하나입니다. 단위 이름은 규칙 층과 같은 `relation-<순번>` 이라 그 판정으로 거릅니다."""
    result = _result_of(row, AnalysisRegion.RELATIONS)
    if result is None:
        return ()
    transcript = MeetingTranscript.of(case.inputs)
    rejected = _rejections(check_outputs(row, case.inputs))
    return tuple(
        _relation_unit(f"relation-{n}", item, transcript, rejected.get(f"relation-{n}", ()))
        for n, item in enumerate(result["relations"], 1)
    )


def _relation_unit(
    unit_id: str, item: _Json, transcript: MeetingTranscript, rejected: tuple[str, ...]
) -> RelationUnit:
    kind, flipped = read_kind(item["kind"])
    ends = (item["target"], item["source"]) if flipped else (item["source"], item["target"])
    source, target = (transcript.proposition(end["id"]) for end in ends)
    if source is None or target is None:
        return RelationUnit(unit_id, None)
    subject = RelationInput(
        family=RelationFamily.MEETING,
        kind=kind.value,
        definition_version=int(item["definition_version"]),
        judgment=item["judgment"],
        conditions=None,
        reason=item["reason"],
        citations=transcript.numbers(item["citations"]),
        source=source,
        target=target,
        scope=transcript.scope,
        reference_point=REFERENCE_POINT,
        evidence=transcript.evidence,
    )
    return RelationUnit(unit_id, subject, rejected)


def _rejections(checks: Iterable[RuleCheck]) -> dict[str, tuple[str, ...]]:
    found: dict[str, tuple[str, ...]] = {}
    for check in checks:
        if check.rule in _PREFILTER and check.verdict is Verdict.VIOLATION:
            found[check.unit] = (*found.get(check.unit, ()), check.reason)
    return found


def _summary_parts(result: _Json | None) -> list[tuple[str, list[tuple[str, tuple[str, ...]]]]]:
    """요약의 원천마다 문장과 그 문장이 참조한 명제 id 입니다. 헤드라인·리드는 묶음만 참조해 명제가 없습니다."""
    if result is None:
        return []
    parts: list[tuple[str, list[tuple[str, tuple[str, ...]]]]] = []
    if headline := result.get("headline"):
        parts.append(("headline", [(headline["text"], ())]))
    if lead := result.get("lead"):
        parts.append(("lead", [(item["text"], ()) for item in lead]))
    parts += [
        (
            f"paragraph-{paragraph['ordinal']}",
            [
                (sentence["text"], tuple(str(each["id"]) for each in sentence["proposals"]))
                for sentence in paragraph["sentences"]
            ],
        )
        for paragraph in result.get("paragraphs", ())
        if paragraph["sentences"]
    ]
    return parts


def _result_of(row: Row, region: AnalysisRegion) -> _Json | None:
    found: _Json | None = row.get("regions", {}).get(region.value, {}).get("result")
    return found
