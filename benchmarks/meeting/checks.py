"""회의 뒤 분석 산출을 판정자 없이 봅니다. 판정은 통과·위반·미적용과 사유입니다.

**미적용은 통과가 아닙니다.** 영역이 실패했거나 볼 산출이 0건이거나 규칙 층이 볼 수 없는 기대(의미 명제)는
미적용으로 세어, 통과율의 분모에 넣지 않습니다. 걸린 산출은 판정자에게 보내지 않고 규칙 위반으로 셉니다.
판정 단위 이름은 산출이면 `decision-1`·`sentence-2-1`, 기대면 `same-1`·`include-<명제>` 입니다.
"""

from collections.abc import Iterator
from enum import StrEnum

from benchmarks.experiment.recording import Row
from benchmarks.grading.rule_checks import RuleCheck, Verdict
from benchmarks.meeting.outputs import ProducedReference, RegionOutputs
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto, MeetingProposalDto
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion

__all__ = ["MeetingRule", "check_outputs"]


class MeetingRule(StrEnum):
    REGION_OUTPUT = "region_output"
    """영역이 볼 산출을 냈나입니다. 실패했거나 0건일 때만 미적용 한 줄이 섭니다."""
    REVISION_MATCHES = "revision_matches"
    EXPECTATION = "expectation"
    SAME_CLUSTER = "same_cluster"
    DIFFERENT_CLUSTER = "different_cluster"
    SUMMARY_INCLUDES = "summary_includes"
    SUMMARY_EXCLUDES = "summary_excludes"
    SUMMARY_UNCHECKED = "summary_unchecked"


def check_outputs(row: Row, inputs: MeetingInputDto) -> tuple[RuleCheck, ...]:
    """산출이 입력에 비춰 지켜야 하는 규칙입니다. 기대값은 보지 않습니다."""
    outputs = RegionOutputs.from_row(row)
    proposals = {item.reference.id.to_string(): item for item in inputs.proposals}
    return (
        *_region_checks(row, outputs),
        *(
            RuleCheck.from_violation(MeetingRule.REVISION_MATCHES, unit, _stale(refs, proposals))
            for unit, refs in _referencing(outputs)
        ),
    )


def _region_checks(row: Row, outputs: RegionOutputs) -> Iterator[RuleCheck]:
    if not outputs.ran:
        reason = str(row.get("error", "영역 산출이 없습니다"))
        yield RuleCheck(MeetingRule.REGION_OUTPUT, "row", Verdict.NOT_APPLIED, reason)
    region = AnalysisRegion.SUMMARY
    if region not in outputs.ran:
        return
    if (failure := outputs.failures.get(region)) is not None:
        reason = f"영역이 실패했습니다: {failure}"
    elif not outputs.sections:
        reason = "볼 산출이 0건입니다"
    else:
        return
    yield RuleCheck(MeetingRule.REGION_OUTPUT, region.value, Verdict.NOT_APPLIED, reason)


def _referencing(outputs: RegionOutputs) -> Iterator[tuple[str, tuple[ProducedReference, ...]]]:
    """명제를 참조하는 산출 전부입니다. 요약의 결정·안건 문장입니다."""
    for index, references in enumerate(outputs.decisions, 1):
        yield f"decision-{index}", references
    for section in outputs.sections:
        for index, references in enumerate(section.sentences, 1):
            yield f"sentence-{section.ordinal}-{index}", references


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
