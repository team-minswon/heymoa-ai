"""관계 종류·끝점·질문 문장·끝점 변화 반응·겹침 정책·후보 상한을 정합니다."""

import re
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.relations.lifecycle import EndpointChange, Reaction, RelationStatus
from heymoa.domain.value_objects.relations.pairs import PairPolicyVo, PairResolution

__all__ = ["PairPolicyRule", "RelationPolicy", "RelationRule"]

_FIELD = re.compile(r"^[a-z][a-z_]{0,31}$")


class RelationRule(BaseModel):
    """관계 한 종류의 정의입니다."""

    model_config = ConfigDict(frozen=True)

    label: str = Field(min_length=1)
    """사람이 읽는 이름입니다."""
    version: int = Field(default=1, gt=0)
    """정의 버전입니다. 뜻을 바꾸면 올립니다."""
    field: str
    """모델 출력 스키마의 칸 이름입니다. 소문자 식별자여야 합니다."""
    priority: int = Field(gt=0)
    """판정 순서입니다."""
    sources: frozenset[ProposalKind]
    targets: frozenset[ProposalKind]
    max_targets: int = Field(gt=0)
    definition: str
    counter_example: str
    question: str
    holds: str
    not_holds: str

    evidence: str | None = None
    """새 관계의 사유입니다. 없으면 라벨을 씁니다."""

    same_kind_only: bool = False
    """같은 종류끼리만 맺는 관계인지 정합니다."""

    def accepts(self, source: ProposalKind, target: ProposalKind) -> bool:
        if self.same_kind_only and source is not target:
            return False
        return source in self.sources and target in self.targets


class PairPolicyRule(BaseModel):
    model_config = ConfigDict(frozen=True)

    kinds: frozenset[str]
    target_kinds: frozenset[ProposalKind] = frozenset()
    resolution: PairResolution
    keep: str | None = None

    def to_domain(self) -> PairPolicyVo:
        return PairPolicyVo(self.kinds, self.target_kinds, self.resolution, self.keep)


class RelationPolicy(BaseModel):
    model_config = ConfigDict(frozen=True)

    relations: dict[str, RelationRule]
    """관계 종류별 정의입니다. 순서가 조립기가 묻는 순서입니다."""
    pair_policies: tuple[PairPolicyRule, ...] = ()
    default_pair_resolution: PairResolution = PairResolution.REVIEW
    reactions: dict[EndpointChange, Reaction]
    """끝점 변화별 반응입니다. 변화 종류 전부를 정해야 합니다."""
    supersession_kinds: frozenset[str] = frozenset()
    """새 관계가 이 종류로 결정을 가리키면 그 결정의 다른 관계를 재확인합니다."""
    readable_statuses: frozenset[RelationStatus]
    """감독·요약이 읽는 관계 상태입니다. 재확인이 필요한 관계는 상태와 관계없이 읽지 않습니다."""
    max_candidates_per_question: int = Field(gt=0)
    """질문 하나에 보여 주는 후보 수입니다. 출력 스키마 enum 의 상한입니다."""
    context_lines: int = Field(ge=0)
    show_graph_path: bool

    @model_validator(mode="after")
    def _references_are_consistent(self) -> Self:
        rules = self.relations.values()
        if len({rule.field for rule in rules}) != len(self.relations):
            raise ValueError("관계의 field가 겹칩니다")
        if len({rule.priority for rule in rules}) != len(self.relations):
            raise ValueError("관계의 priority가 겹칩니다")
        if bad := [rule.field for rule in rules if not _FIELD.match(rule.field)]:
            raise ValueError(f"field는 소문자 식별자여야 합니다: {bad}")
        if missing := set(EndpointChange) - set(self.reactions):
            raise ValueError(f"끝점 변화의 반응이 빠졌습니다: {sorted(missing)}")
        names = set(self.relations)
        for policy in self.pair_policies:
            if unknown := policy.kinds - names:
                raise ValueError(f"겹침 정책이 없는 관계를 가리킵니다: {sorted(unknown)}")
            policy.to_domain()
        if unknown := self.supersession_kinds - names:
            raise ValueError(f"대체 신호가 없는 관계를 가리킵니다: {sorted(unknown)}")
        if closed := [status for status in self.readable_statuses if status.is_closed()]:
            raise ValueError(f"닫힌 상태는 읽을 수 없습니다: {closed}")
        if self.default_pair_resolution is PairResolution.PREFER:
            raise ValueError("기본 겹침 정책은 PREFER일 수 없습니다")
        return self

    def rule(self, kind: str) -> RelationRule:
        return self.relations[kind]

    def for_source(self, kind: ProposalKind) -> tuple[tuple[str, RelationRule], ...]:
        """이 종류의 명제가 출발할 수 있는 관계를 정책 순서대로 냅니다."""
        return tuple((name, rule) for name, rule in self.relations.items() if kind in rule.sources)

    def targets_of(self, kind: ProposalKind) -> frozenset[ProposalKind]:
        """이 종류가 가리킬 수 있는 도착 종류입니다."""
        return frozenset(
            target
            for _, rule in self.for_source(kind)
            for target in rule.targets
            if rule.accepts(kind, target)
        )

    def accepts(self, relation: str, source: ProposalKind, target: ProposalKind) -> bool:
        return relation in self.relations and self.relations[relation].accepts(source, target)

    def pair_policy_for(self, kinds: frozenset[str], target: ProposalKind) -> PairPolicyVo:
        """한 대상에 함께 나온 관계 집합에 맞는 겹침 정책을 찾습니다.

        Returns:
            표에 없으면 기본 정책입니다.
        """
        for rule in self.pair_policies:
            policy = rule.to_domain()
            if policy.applies(kinds, target):
                return policy
        return PairPolicyVo(kinds, frozenset(), self.default_pair_resolution)
