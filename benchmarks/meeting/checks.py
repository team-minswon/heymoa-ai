"""회의 뒤 분석 산출을 판정자 없이 봅니다. 판정은 통과·위반·미적용과 사유입니다.

**미적용은 통과가 아닙니다.** 영역이 실패했거나 볼 산출이 0건이거나 규칙 층이 볼 수 없는 기대(의미 명제)는
미적용으로 세어, 통과율의 분모에 넣지 않습니다. 걸린 산출은 판정자에게 보내지 않고 규칙 위반으로 셉니다.
판정 단위 이름은 산출이면 `relation-1`·`sentence-2-1`, 기대면 `pair-<출발>-<도착>`·`include-<명제>` 입니다.
"""

from collections.abc import Iterator
from enum import StrEnum

from benchmarks.experiment.recording import Row
from benchmarks.grading.rule_checks import RuleCheck, Verdict
from benchmarks.meeting.outputs import ProducedReference, ProducedRelation, RegionOutputs
from benchmarks.meeting.vocabulary import meeting_rule
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto, MeetingProposalDto
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.domain.value_objects.meeting_relation import RelationJudgment

__all__ = ["MeetingRule", "check_outputs"]


class MeetingRule(StrEnum):
    REGION_OUTPUT = "region_output"
    """영역이 볼 산출을 냈나입니다. 실패했거나 0건일 때만 미적용 한 줄이 섭니다."""
    KIND_ACCEPTS = "kind_accepts"
    """관계 종류가 두 끝점의 명제 종류를 받고, 정의 버전이 지금 정의와 같은지입니다."""
    REVISION_MATCHES = "revision_matches"
    CITATIONS_IN_INPUT = "citations_in_input"
    PROPOSED_HAS_CITATION = "proposed_has_citation"
    EXPECTATION = "expectation"
    EXPECTED_PAIR = "expected_pair"
    FORBIDDEN_PAIR = "forbidden_pair"
    EXCLUDED_PROPOSAL = "excluded_proposal"
    EVALUATION_AXIS = "evaluation_axis"
    EVALUATION_MEANING = "evaluation_meaning"
    SAME_CLUSTER = "same_cluster"
    DIFFERENT_CLUSTER = "different_cluster"
    SUMMARY_INCLUDES = "summary_includes"
    SUMMARY_EXCLUDES = "summary_excludes"
    SUMMARY_UNCHECKED = "summary_unchecked"


def check_outputs(row: Row, inputs: MeetingInputDto) -> tuple[RuleCheck, ...]:
    """산출이 입력에 비춰 지켜야 하는 규칙입니다. 기대값은 보지 않습니다."""
    outputs = RegionOutputs.from_row(row)
    proposals = {item.reference.id.to_string(): item for item in inputs.proposals}
    utterances = frozenset(item.id.to_string() for item in inputs.utterances)
    return (
        *_region_checks(row, outputs),
        *(
            check
            for index, relation in enumerate(outputs.relations, 1)
            for check in _relation_checks(f"relation-{index}", relation, proposals)
        ),
        *(
            RuleCheck.from_violation(
                MeetingRule.CITATIONS_IN_INPUT, unit, _outside(citations, utterances)
            )
            for unit, _, citations in _citing_outputs(outputs)
        ),
        *(
            RuleCheck.from_violation(MeetingRule.REVISION_MATCHES, unit, _stale(refs, proposals))
            for unit, refs in _referencing(outputs)
        ),
    )


def _region_checks(row: Row, outputs: RegionOutputs) -> Iterator[RuleCheck]:
    if not outputs.ran:
        reason = str(row.get("error", "영역 산출이 없습니다"))
        yield RuleCheck(MeetingRule.REGION_OUTPUT, "row", Verdict.NOT_APPLIED, reason)
    empty = {
        AnalysisRegion.RELATIONS: not outputs.relations,
        AnalysisRegion.EVALUATION: not outputs.observations,
        AnalysisRegion.SUMMARY: not outputs.clusters,
    }
    for region in AnalysisRegion:
        if region not in outputs.ran:
            continue
        if (failure := outputs.failures.get(region)) is not None:
            reason = f"영역이 실패했습니다: {failure}"
        elif empty[region]:
            reason = "볼 산출이 0건입니다"
        else:
            continue
        yield RuleCheck(MeetingRule.REGION_OUTPUT, region.value, Verdict.NOT_APPLIED, reason)


def _relation_checks(
    unit: str, relation: ProducedRelation, proposals: dict[str, MeetingProposalDto]
) -> tuple[RuleCheck, RuleCheck]:
    if relation.judgment is RelationJudgment.UNCERTAIN:
        cited = RuleCheck(
            MeetingRule.PROPOSED_HAS_CITATION, unit, Verdict.NOT_APPLIED, "UNCERTAIN 관계입니다"
        )
    else:
        missing = None if relation.citations else "PROPOSED 관계에 근거 발화가 없습니다"
        cited = RuleCheck.from_violation(MeetingRule.PROPOSED_HAS_CITATION, unit, missing)
    return _kind_check(unit, relation, proposals), cited


def _kind_check(
    unit: str, relation: ProducedRelation, proposals: dict[str, MeetingProposalDto]
) -> RuleCheck:
    source, target = proposals.get(relation.source.id), proposals.get(relation.target.id)
    if source is None or target is None:
        return RuleCheck(
            MeetingRule.KIND_ACCEPTS, unit, Verdict.NOT_APPLIED, "끝점이 입력에 없습니다"
        )
    kind = relation.kind
    rule = meeting_rule(kind)
    current = rule.version
    if not rule.accepts(source.kind, target.kind):
        violation = f"{kind} 는 {source.kind} → {target.kind} 를 받지 않습니다"
    elif relation.definition_version != current:
        violation = f"정의 버전 {relation.definition_version} 이 지금 정의 {current} 와 다릅니다"
    else:
        violation = None
    return RuleCheck.from_violation(MeetingRule.KIND_ACCEPTS, unit, violation)


def _citing_outputs(
    outputs: RegionOutputs,
) -> Iterator[tuple[str, tuple[ProducedReference, ...], tuple[str, ...]]]:
    """근거 발화를 다는 산출입니다. 단위 이름과 참조한 명제와 인용 발화입니다."""
    for index, relation in enumerate(outputs.relations, 1):
        yield f"relation-{index}", (relation.source, relation.target), relation.citations
    for index, context in enumerate(outputs.contexts, 1):
        yield f"context-{index}", context.proposals, context.citations
    for index, observation in enumerate(outputs.observations, 1):
        yield f"observation-{index}", observation.proposals, observation.citations


def _referencing(outputs: RegionOutputs) -> Iterator[tuple[str, tuple[ProducedReference, ...]]]:
    """명제를 참조하는 산출 전부입니다. 근거를 다는 산출과 요약 문장·미결 목록입니다."""
    for unit, references, _ in _citing_outputs(outputs):
        yield unit, references
    for paragraph in outputs.paragraphs:
        for index, references in enumerate(paragraph.sentences, 1):
            yield f"sentence-{paragraph.ordinal}-{index}", references
        if paragraph.open:
            yield f"open-{paragraph.ordinal}", paragraph.open


def _outside(citations: tuple[str, ...], utterances: frozenset[str]) -> str | None:
    outside = [citation for citation in citations if citation not in utterances]
    return f"입력 밖 발화를 인용했습니다: {', '.join(outside)}" if outside else None


def _stale(
    references: tuple[ProducedReference, ...], proposals: dict[str, MeetingProposalDto]
) -> str | None:
    for reference in references:
        found = proposals.get(reference.id)
        if found is None:
            return f"입력에 없는 명제입니다: {reference.id}"
        if found.reference.revision != reference.revision:
            return f"{reference.id} 의 revision {reference.revision} 이 입력 {found.reference.revision} 과 다릅니다"
    return None
