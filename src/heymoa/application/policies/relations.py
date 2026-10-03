"""관계 종류·끝점·질문 문장·끝점 변화 반응·겹침 정책·후보 상한입니다.

관계를 더하거나 문장·반응을 바꿀 때 코드를 고치지 않고 이 정책 파일만 바꿉니다. 관계 종류는
server 계약의 값이기도 해서, 정책만 바꾸고 계약을 안 바꾸면 계약 대조 테스트가 막습니다.
"""

import re
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.relation_lifecycle import EndpointChange, Reaction, RelationStatus
from heymoa.domain.value_objects.relation_pairs import PairPolicyVo, PairResolution

__all__ = ["PairPolicyRule", "RelationPolicy", "RelationRule"]

_FIELD = re.compile(r"^[a-z][a-z_]{0,31}$")


class RelationRule(BaseModel):
    """관계 한 종류입니다. 질문 문장은 조립기가 출발 종류마다 묻는 데 씁니다."""

    model_config = ConfigDict(frozen=True)

    label: str = Field(min_length=1)
    """사람이 읽는 이름입니다. 회의 뒤 RELATIONS 가 관계마다 이 이름을 실어 보냅니다."""
    version: int = Field(default=1, gt=0)
    """정의 버전입니다. 뜻을 바꾸면 올리고, 저장된 관계는 당시 버전으로 계속 읽습니다."""
    field: str
    """모델 출력 스키마의 칸 이름입니다. 소문자 식별자여야 합니다."""
    priority: int = Field(gt=0)
    """판정 순서입니다. 겹침 정책과는 관계없습니다."""
    sources: frozenset[ProposalKind]
    targets: frozenset[ProposalKind]
    max_targets: int = Field(gt=0)
    definition: str
    counter_example: str
    question: str
    holds: str
    not_holds: str

    same_kind_only: bool = False
    """같은 종류끼리만 맺는 관계입니다. 구체화처럼 상하가 같은 층에서만 성립할 때 켭니다."""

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
    """관계 종류 → 정의입니다. 순서가 곧 조립기가 묻는 순서입니다."""
    pair_policies: tuple[PairPolicyRule, ...] = ()
    default_pair_resolution: PairResolution = PairResolution.REVIEW
    reactions: dict[EndpointChange, Reaction]
    """끝점 변화 → 반응입니다. 변화 종류 전부를 정해야 합니다."""
    supersession_kinds: frozenset[str] = frozenset()
    """새 관계가 이 종류로 결정을 가리키면, 그 결정의 다른 관계를 재확인합니다.

    반박을 여기 두면 반박이 달린 결정의 관계가 전부 재확인으로 빠집니다(PRO-48 열린 결정).
    """
    readable_statuses: frozenset[RelationStatus]
    """감독·요약이 읽는 관계 상태입니다. 재확인 필요 표시가 켜진 관계는 상태와 관계없이 읽지 않습니다."""
    max_arrivals: int = Field(gt=0)
    """한 cycle에 관계를 묻는 새 명제 수입니다. 넘는 명제는 다음 cycle이 먼저 생긴 것부터 잇습니다.
    도착 하나가 판정 호출 하나라 cycle의 관계 지연과 비용이 이 값에 비례합니다."""
    max_candidates: int = Field(gt=0)
    """관계 후보 전체 상한입니다."""
    retrieval_candidates: int = Field(ge=0)
    """같은 묶음·같은 안건 구간 밖에서 검색으로 더하는 후보 수입니다."""
    max_candidates_per_question: int = Field(gt=0)
    """질문 하나에 보여 주는 후보 수입니다. 출력 스키마 enum 상한이라 바꾸면 캐시가 갈립니다."""
    skip_when_no_candidates: bool
    context_lines: int = Field(ge=0)
    show_graph_path: bool
    judge: Literal["llm", "jev"] = "llm"
    """관계를 누가 판정하나입니다. `jev` 는 판정자 스위치(`policies.live.judge_enabled`)가 켜져
    있을 때만 서고, 꺼져 있으면 LLM 판정으로 물러섭니다."""
    judge_threshold: float = Field(default=0.3, ge=0, le=1)
    """Jev 판정에서 관계로 받는 점수 하한입니다. 실험(09-28 A/B)에서 0.3 이 LLM 판정과
    구조 지표가 같았습니다."""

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
        """이 종류가 가리킬 수 있는 도착 종류입니다. 같은 종류끼리만 맺는 관계는 자기 종류만 냅니다."""
        return frozenset(
            target
            for _, rule in self.for_source(kind)
            for target in rule.targets
            if rule.accepts(kind, target)
        )

    def accepts(self, relation: str, source: ProposalKind, target: ProposalKind) -> bool:
        return relation in self.relations and self.relations[relation].accepts(source, target)

    def pair_policy_for(self, kinds: frozenset[str], target: ProposalKind) -> PairPolicyVo:
        """한 대상에 함께 나온 관계 집합에 맞는 정책입니다. 표에 없으면 기본 정책입니다."""
        for rule in self.pair_policies:
            policy = rule.to_domain()
            if policy.applies(kinds, target):
                return policy
        return PairPolicyVo(kinds, frozenset(), self.default_pair_resolution)
