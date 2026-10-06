"""회의 분석 데이터셋의 `expect/` 한 장과 그것을 산출에 대조하는 법입니다.

뜻은 파일마다 실린 `expectKeys` 가 정의합니다. 모르는 키는 읽을 때 거절하고, 요약의 추가 키(`min_clusters` 등)만
받아 두어 "미적용" 으로 셉니다. 기대 하나가 판정 하나이고, 산출이 무엇이든 같은 단위가 섭니다 — 영역이 실패하면
그 단위들을 그대로 미적용으로 바꿉니다.
"""

from dataclasses import replace
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator

from benchmarks.grading.rule_checks import RuleCheck, Verdict
from benchmarks.meeting.checks import MeetingRule
from benchmarks.meeting.outputs import RegionOutputs
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion

__all__ = ["MeetingExpectation"]

_RETIRED_KEYS = frozenset({"evaluation", "relations"})
"""회의 뒤 분석이 더 내지 않는 영역의 기대 키입니다."""


class _SummaryExpectation(BaseModel):
    """네 키 밖의 키는 받아 두기만 합니다. 규칙 층이 아직 보지 않는 기대입니다.

    묶음은 요약 안건의 명제입니다(`same_cluster` 같은 키 이름은 데이터셋이 정한 그대로입니다). 포함·제외는
    요약의 결정·안건 문장의 명제 참조로만 봅니다. 의미가 남았는지는 판정자 몫입니다.
    """

    model_config = ConfigDict(frozen=True, extra="allow")

    same_cluster: tuple[tuple[str, ...], ...]
    different_cluster: tuple[tuple[str, str], ...]
    must_include: tuple[str, ...]
    must_exclude: tuple[str, ...]

    def check(self, outputs: RegionOutputs) -> tuple[RuleCheck, ...]:
        homes = self._homes(outputs)
        referenced = outputs.summary_references
        return (
            *self._same_cluster_checks(homes),
            *self._different_cluster_checks(homes),
            *self._include_checks(referenced),
            *self._exclude_checks(referenced),
            *self._unchecked_checks(),
        )

    def _homes(self, outputs: RegionOutputs) -> dict[str, frozenset[int]]:
        """묶음 기대에 나온 명제마다 그 명제가 놓인 묶음 순번입니다."""
        grouped = {p for group in (*self.same_cluster, *self.different_cluster) for p in group}
        return {
            proposal: frozenset(s.ordinal for s in outputs.sections if proposal in s.nodes)
            for proposal in grouped
        }

    def _same_cluster_checks(self, homes: dict[str, frozenset[int]]) -> tuple[RuleCheck, ...]:
        return tuple(
            _same_cluster_check(f"same-{index}", group, homes)
            for index, group in enumerate(self.same_cluster, 1)
        )

    def _different_cluster_checks(self, homes: dict[str, frozenset[int]]) -> tuple[RuleCheck, ...]:
        return tuple(
            _different_cluster_check(f"different-{index}", pair, homes)
            for index, pair in enumerate(self.different_cluster, 1)
        )

    def _include_checks(self, referenced: frozenset[str]) -> tuple[RuleCheck, ...]:
        return tuple(
            RuleCheck.from_violation(
                MeetingRule.SUMMARY_INCLUDES,
                f"include-{proposal}",
                None if proposal in referenced else "요약 문장에 참조가 없습니다",
            )
            for proposal in self.must_include
        )

    def _exclude_checks(self, referenced: frozenset[str]) -> tuple[RuleCheck, ...]:
        return tuple(
            RuleCheck.from_violation(
                MeetingRule.SUMMARY_EXCLUDES,
                f"exclude-{proposal}",
                "요약 문장에서 참조했습니다" if proposal in referenced else None,
            )
            for proposal in self.must_exclude
        )

    def _unchecked_checks(self) -> tuple[RuleCheck, ...]:
        """받아 두기만 한 추가 키마다 미적용 한 줄입니다."""
        return tuple(
            RuleCheck(
                MeetingRule.SUMMARY_UNCHECKED,
                key,
                Verdict.NOT_APPLIED,
                "규칙 층이 아직 보지 않는 기대입니다",
            )
            for key in sorted(self.model_extra or {})
        )


def _same_cluster_check(
    unit: str, group: tuple[str, ...], homes: dict[str, frozenset[int]]
) -> RuleCheck:
    if absent := [proposal for proposal in group if not homes[proposal]]:
        return RuleCheck.from_violation(
            MeetingRule.SAME_CLUSTER, unit, f"묶음에 없는 명제입니다: {', '.join(absent)}"
        )
    shared = frozenset.intersection(*(homes[proposal] for proposal in group))
    violation = None if shared else "한 묶음에 모이지 않았습니다"
    return RuleCheck.from_violation(MeetingRule.SAME_CLUSTER, unit, violation)


def _different_cluster_check(
    unit: str, pair: tuple[str, str], homes: dict[str, frozenset[int]]
) -> RuleCheck:
    first, second = homes[pair[0]], homes[pair[1]]
    if not first or not second:
        return RuleCheck(
            MeetingRule.DIFFERENT_CLUSTER, unit, Verdict.NOT_APPLIED, "묶음에 없는 명제가 있습니다"
        )
    violation = "같은 묶음에 놓였습니다" if first & second else None
    return RuleCheck.from_violation(MeetingRule.DIFFERENT_CLUSTER, unit, violation)


class _Comparison(Protocol):
    def check(self, outputs: RegionOutputs) -> tuple[RuleCheck, ...]: ...


class MeetingExpectation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)

    why: str
    expect_keys: dict[str, str] = Field(alias="expectKeys")
    summary: _SummaryExpectation

    @model_validator(mode="before")
    @classmethod
    def _skip_retired(cls, data: Any) -> Any:
        """회의 뒤 분석이 더 내지 않는 영역(평가·회의 안 관계)의 기대가 실린 expect 장도 읽습니다. 대조하지 않습니다."""
        if isinstance(data, dict):
            return {key: value for key, value in data.items() if key not in _RETIRED_KEYS}
        return data

    def check(self, outputs: RegionOutputs) -> tuple[RuleCheck, ...]:
        """기록 줄이 돌린 영역의 기대만 대조합니다. 자리가 돌리지 않은 영역은 그 자리의 측정이 아닙니다."""
        parts: dict[AnalysisRegion, _Comparison] = {AnalysisRegion.SUMMARY: self.summary}
        checks: list[RuleCheck] = []
        for region, part in parts.items():
            if region not in outputs.ran:
                continue
            failure = outputs.failures.get(region)
            if failure is None:
                checks.extend(part.check(outputs))
                continue
            reason = f"{region.value} 영역이 실패해 대조할 산출이 없습니다: {failure}"
            checks.extend(
                replace(check, verdict=Verdict.NOT_APPLIED, reason=reason)
                for check in part.check(RegionOutputs())
            )
        return tuple(checks)
