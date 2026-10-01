"""회의 분석 데이터셋의 `expect/` 한 장과 그것을 산출에 대조하는 법입니다.

뜻은 파일마다 실린 `expectKeys` 가 정의합니다. 모르는 키는 읽을 때 거절하고, 요약의 추가 키(`min_clusters` 등)만
받아 두어 "미적용" 으로 셉니다. 기대 하나가 판정 하나이고, 산출이 무엇이든 같은 단위가 섭니다 — 영역이 실패하면
그 단위들을 그대로 미적용으로 바꿉니다.
"""

from dataclasses import dataclass, replace
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator

from benchmarks.grading.rule_checks import RuleCheck, Verdict
from benchmarks.meeting.checks import MeetingRule
from benchmarks.meeting.outputs import ProducedObservation, ProducedRelation, RegionOutputs
from benchmarks.meeting.vocabulary import read_kind
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion, EvaluationAxis
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind, RelationJudgment

__all__ = ["MeetingExpectation"]

_STRICT = ConfigDict(frozen=True, extra="forbid")


# expect 한 장의 키 구조와 그 대조는 expectKeys 가 바뀔 때 같이 바뀌어 한 파일에 둡니다.
class _PairExpectation(BaseModel):
    """source → target 방향으로 `kinds` 중 하나를 요구합니다. 명제는 TSID 문자열입니다."""

    model_config = _STRICT

    source: str
    target: str
    kinds: frozenset[MeetingRelationKind] = Field(min_length=1)
    required: bool
    judgments: frozenset[RelationJudgment] = Field(min_length=1)
    citations_any: tuple[str, ...]

    @model_validator(mode="before")
    @classmethod
    def _read_legacy_kinds(cls, data: Any) -> Any:
        """옛 이름 기대값을 지금 종류로 바꿔 읽습니다. 방향이 뒤집힌 종류면 source·target 을 바꿉니다."""
        if not isinstance(data, dict) or not isinstance(data.get("kinds"), list):
            return data
        read = [read_kind(name) for name in data["kinds"]]
        flipped = {reverse for _, reverse in read}
        if len(flipped) > 1:
            raise ValueError("방향이 뒤집힌 옛 종류와 아닌 종류를 한 쌍에 섞을 수 없습니다")
        data = {**data, "kinds": [kind.value for kind, _ in read]}
        if True in flipped:
            data["source"], data["target"] = data["target"], data["source"]
        return data

    def check(self, relations: tuple[ProducedRelation, ...]) -> RuleCheck:
        """같은 방향의 관계 중 하나라도 기대를 다 만족하면 통과입니다. 필수가 아닌 쌍이 없으면 미적용입니다."""
        unit = f"pair-{self.source}-{self.target}"
        along = [r for r in relations if (r.source.id, r.target.id) == (self.source, self.target)]
        if not along and not self.required:
            return RuleCheck(
                MeetingRule.EXPECTED_PAIR, unit, Verdict.NOT_APPLIED, "필수가 아닌 쌍이 없습니다"
            )
        if not along:
            flipped = any(
                r.source.id == self.target and r.target.id == self.source for r in relations
            )
            reason = "방향이 뒤집혔습니다" if flipped else "관계가 없습니다"
            return RuleCheck.from_violation(MeetingRule.EXPECTED_PAIR, unit, reason)
        mismatches = [self._mismatch(relation) for relation in along]
        found = None if None in mismatches else mismatches[0]
        return RuleCheck.from_violation(MeetingRule.EXPECTED_PAIR, unit, found)

    def _mismatch(self, relation: ProducedRelation) -> str | None:
        if relation.kind not in self.kinds:
            return f"종류 {relation.kind} 가 기대 {', '.join(sorted(self.kinds))} 밖입니다"
        if relation.judgment not in self.judgments:
            return f"판단 {relation.judgment} 가 기대 밖입니다"
        if self.citations_any and not set(relation.citations) & set(self.citations_any):
            return "기대한 근거 발화를 하나도 인용하지 않았습니다"
        return None


class _RelationExpectation(BaseModel):
    model_config = _STRICT

    pairs: tuple[_PairExpectation, ...]
    forbid: tuple[tuple[str, str], ...]
    """종류·방향과 무관하게 두 명제 사이의 모든 관계를 금지합니다."""
    exclude: tuple[str, ...]
    """관계 양 끝과 맥락 설명에 나오면 안 되는 명제입니다."""

    def check(self, outputs: RegionOutputs) -> tuple[RuleCheck, ...]:
        relations = outputs.relations
        linked = {ref.id for r in relations for ref in (r.source, r.target)} | {
            ref.id for context in outputs.contexts for ref in context.proposals
        }
        return (
            *(pair.check(relations) for pair in self.pairs),
            *(
                RuleCheck.from_violation(
                    MeetingRule.FORBIDDEN_PAIR,
                    f"forbid-{first}-{second}",
                    "금지한 두 명제를 이었습니다"
                    if any(r.joins(first, second) for r in relations)
                    else None,
                )
                for first, second in self.forbid
            ),
            *(
                RuleCheck.from_violation(
                    MeetingRule.EXCLUDED_PROPOSAL,
                    f"exclude-{proposal}",
                    "관계·맥락 설명에 나왔습니다" if proposal in linked else None,
                )
                for proposal in self.exclude
            ),
        )


class _EvaluationExpectation(BaseModel):
    model_config = _STRICT

    axis: EvaluationAxis
    proposals: tuple[str, ...] = Field(min_length=1)
    must_mention: tuple[str, ...]
    """의미 명제입니다. 문자열 일치로 보지 않습니다."""
    must_not_mention: tuple[str, ...]

    def check(
        self, index: int, observations: tuple[ProducedObservation, ...]
    ) -> tuple[RuleCheck, ...]:
        """축과 근거 명제는 규칙 층이 보고, 의미 명제는 판정자 몫이라 미적용으로 남깁니다."""
        unit = f"evaluation-{index}-{self.axis.value}"
        seen = any(
            o.axis is self.axis and {p.id for p in o.proposals} & set(self.proposals)
            for o in observations
        )
        axis = RuleCheck.from_violation(
            MeetingRule.EVALUATION_AXIS,
            unit,
            None if seen else "그 축에서 기대 명제를 근거로 한 관찰이 없습니다",
        )
        if not (self.must_mention or self.must_not_mention):
            return (axis,)
        meaning = RuleCheck(
            MeetingRule.EVALUATION_MEANING,
            unit,
            Verdict.NOT_APPLIED,
            "must_mention·must_not_mention 은 의미 명제라 판정자가 봅니다",
            needs_judge=True,
        )
        return axis, meaning


class _SummaryExpectation(BaseModel):
    """네 키 밖의 키는 받아 두기만 합니다. 규칙 층이 아직 보지 않는 기대입니다.

    묶음은 최종 묶음의 구성원과 뿌리 안건입니다 — 나눈 묶음의 안건은 여러 묶음에 있습니다. 포함·제외는 요약
    문장이나 미결 목록의 명제 참조로만 봅니다. 의미가 남았는지는 판정자 몫입니다.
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
            proposal: frozenset(c.ordinal for c in outputs.clusters if proposal in c.nodes)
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
                None if proposal in referenced else "문장·미결 목록에 참조가 없습니다",
            )
            for proposal in self.must_include
        )

    def _exclude_checks(self, referenced: frozenset[str]) -> tuple[RuleCheck, ...]:
        return tuple(
            RuleCheck.from_violation(
                MeetingRule.SUMMARY_EXCLUDES,
                f"exclude-{proposal}",
                "문장·미결 목록에서 참조했습니다" if proposal in referenced else None,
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


@dataclass(frozen=True, slots=True)
class _Evaluations:
    items: tuple[_EvaluationExpectation, ...]

    def check(self, outputs: RegionOutputs) -> tuple[RuleCheck, ...]:
        return tuple(
            check
            for index, item in enumerate(self.items, 1)
            for check in item.check(index, outputs.observations)
        )


class MeetingExpectation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)

    why: str
    expect_keys: dict[str, str] = Field(alias="expectKeys")
    relations: _RelationExpectation
    evaluation: tuple[_EvaluationExpectation, ...]
    summary: _SummaryExpectation

    def check(self, outputs: RegionOutputs) -> tuple[RuleCheck, ...]:
        """기록 줄이 돌린 영역의 기대만 대조합니다. 자리가 돌리지 않은 영역은 그 자리의 측정이 아닙니다."""
        parts: dict[AnalysisRegion, _Comparison] = {
            AnalysisRegion.RELATIONS: self.relations,
            AnalysisRegion.EVALUATION: _Evaluations(self.evaluation),
            AnalysisRegion.SUMMARY: self.summary,
        }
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
