"""주장 단위 판정 과제에 싣는 입력입니다.

**판정 입력에 싣지 않을 것은 타입이 애초에 받지 않습니다.** 브랜치·조건 이름, 제품 모델 이름, 기존 점수,
제품 프롬프트 문장이 그것입니다. 칸이 없어야 부르는 쪽이 실수로 싣지 못합니다.
근거 조각의 번호는 호출부가 입력 안에서 고유하게 붙입니다. 과제 다섯의 입력과, 자리가 그 입력을 묶어 채점에 넘기는
단위(`Statements`·`RelationUnit`·`SummaryLoss`)는 프롬프트의 입력 절이 바뀔 때 같이 바뀌어 한 파일에 둡니다.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from benchmarks.experiment.definition import Workflow
from benchmarks.grading.claims.model_io.outputs import ClaimKind, Origin
from benchmarks.meeting.vocabulary import meeting_rule
from heymoa.domain.value_objects.relations.meeting_relation import MeetingRelationKind
from heymoa.domain.value_objects.relations.project_relation import ProjectRelationKind

__all__ = [
    "CoverageInput",
    "DecompositionInput",
    "EvidenceScope",
    "Exchange",
    "LabelInput",
    "Numbered",
    "PairInput",
    "Proposition",
    "RelationFamily",
    "RelationInput",
    "RelationKind",
    "RelationUnit",
    "SourceText",
    "Span",
    "Statements",
    "Summary",
    "SummaryLoss",
]


@dataclass(frozen=True, slots=True)
class Numbered:
    """번호가 붙은 조각 하나입니다. 근거 조각·원문 위치·요약 문장이 이 모양입니다."""

    number: int
    text: str


@dataclass(frozen=True, slots=True)
class Span:
    """첫·끝 번호입니다. 끝 번호를 포함합니다."""

    first: int
    last: int

    def __post_init__(self) -> None:
        if self.first > self.last:
            raise ValueError(f"범위의 첫 번호가 끝 번호보다 큽니다: {self.first}~{self.last}")

    def covers(self, other: "Span") -> bool:
        return self.first <= other.first and other.last <= self.last


@dataclass(frozen=True, slots=True)
class EvidenceScope:
    """판정에 필요한 근거 범위와 실제로 실은 범위입니다.

    제품이 받은 근거 조각이 하나도 없으면 `required` 가 비고, 그때는 실을 것도 없어 완전합니다.
    필요한 근거를 하나도 못 실었으면 `loaded` 만 비어 있습니다.
    """

    required: Span | None
    loaded: Span | None

    def is_complete(self) -> bool:
        if self.required is None:
            return True
        return self.loaded is not None and self.loaded.covers(self.required)


@dataclass(frozen=True, slots=True)
class Exchange:
    """채팅에서 이 턴 앞의 질문과 답 하나입니다."""

    question: str
    answer: str


@dataclass(frozen=True, slots=True)
class SourceText:
    """분해할 글의 항목 하나입니다. 줄 번호가 원문 위치입니다."""

    source_id: str
    lines: tuple[Numbered, ...]


@dataclass(frozen=True, slots=True)
class DecompositionInput:
    """과제 1 입력입니다. lane 은 원천 머리의 모양을 고릅니다(`rendering.py`)."""

    sources: tuple[SourceText, ...]
    lane: Workflow

    def positions(self) -> dict[str, frozenset[int]]:
        """원천 id 마다 실은 위치 번호입니다."""
        return {
            source.source_id: frozenset(line.number for line in source.lines)
            for source in self.sources
        }


@dataclass(frozen=True, slots=True)
class LabelInput:
    """과제 2 입력입니다. 대화 이력은 채팅만 싣습니다."""

    lane: Workflow
    scope: EvidenceScope
    evidence: tuple[Numbered, ...]
    claim: str
    citations: tuple[int, ...]
    history: tuple[Exchange, ...] = ()


@dataclass(frozen=True, slots=True)
class CoverageInput:
    """과제 3 입력입니다. 후보 요약의 문장 중 실은 것과 전체 문장 수입니다."""

    claim: str
    kind: ClaimKind
    sentences: tuple[Numbered, ...]
    total_sentences: int

    def is_empty_output(self) -> bool:
        """후보가 빈 산출인가입니다. 그러면 판정자를 부르지 않고 빠짐으로 기록합니다."""
        return self.total_sentences == 0


@dataclass(frozen=True, slots=True)
class Proposition:
    """관계 끝점 명제입니다. 상태는 관계를 만들 때 입력에 실렸던 상태입니다."""

    kind: str
    content: str
    status: str
    citations: tuple[int, ...]


type RelationKind = MeetingRelationKind | ProjectRelationKind


class RelationFamily(StrEnum):
    """관계 무리입니다. 무리마다 종류 설명이 다르고 프로젝트 관계만 조건 칸이 있습니다."""

    MEETING = "meeting"
    PROJECT = "project"

    def kinds(self) -> tuple[RelationKind, ...]:
        """도메인이 정의한 종류입니다. 판정자에게 이 순서로 보입니다."""
        return tuple(MeetingRelationKind if self is RelationFamily.MEETING else ProjectRelationKind)

    def has_conditions(self) -> bool:
        return self is RelationFamily.PROJECT


@dataclass(frozen=True, slots=True)
class RelationInput:
    """과제 4 입력입니다. 규칙 층(`accepts`·인용 범위)을 통과한 관계만 옵니다."""

    family: RelationFamily
    kind: str
    definition_version: int
    """관계를 만들 때의 종류 정의 버전입니다. 판정자 종류 설명의 버전과 다르면 부르지 않습니다."""

    judgment: str
    conditions: str | None
    reason: str
    """도구가 적은 이유입니다."""

    citations: tuple[int, ...]
    source: Proposition
    target: Proposition
    scope: EvidenceScope
    reference_point: str
    """판정 기준 시점입니다. 회의 뒤 분석은 회의 끝입니다."""

    evidence: tuple[Numbered, ...]

    def __post_init__(self) -> None:
        if self.kind not in {kind.value for kind in self.family.kinds()}:
            raise ValueError(f"{self.family.value} 관계에 없는 종류입니다: {self.kind}")
        if self.conditions is not None and not self.family.has_conditions():
            raise ValueError("조건은 프로젝트 관계만 가집니다")

    @property
    def current_version(self) -> int:
        """도메인이 지금 들고 있는 이 종류의 정의 버전입니다. 판정자 종류 설명도 이 버전입니다."""
        (kind,) = (each for each in self.family.kinds() if each.value == self.kind)
        if isinstance(kind, MeetingRelationKind):
            return meeting_rule(kind).version
        return kind.definition.version

    def is_current_definition(self) -> bool:
        """관계를 만든 정의 버전이 지금 정의와 같은가입니다. 옛 정의의 설명은 코드에 없습니다."""
        return self.definition_version == self.current_version


@dataclass(frozen=True, slots=True)
class Summary:
    """짝비교할 요약 하나입니다. id 는 순서를 바꿔 물은 답을 되돌리는 데만 쓰고 싣지 않습니다."""

    summary_id: str
    text: str


@dataclass(frozen=True, slots=True)
class PairInput:
    """과제 5 입력입니다. 전사가 잘렸거나 요약이 비면 부르지 않습니다."""

    transcript: tuple[Numbered, ...]
    scope: EvidenceScope
    first: Summary
    second: Summary

    def is_complete(self) -> bool:
        texts = (self.first.text, self.second.text)
        return self.scope.is_complete() and all(text.strip() for text in texts)


@dataclass(frozen=True, slots=True)
class Statements:
    """제품 산출 하나(또는 기준 요약 하나)를 주장으로 나눌 글과, 그 주장을 비출 근거입니다.

    과제 1 로 `sources` 를 나누고 주장마다 과제 2 로 `evidence` 에 비춥니다.
    """

    unit_id: str
    sources: tuple[SourceText, ...]
    lane: Workflow
    scope: EvidenceScope
    evidence: tuple[Numbered, ...]
    citations: Mapping[tuple[str, int], tuple[int, ...]] = field(default_factory=dict)
    """(원천 id, 위치) 마다 산출이 인용한 근거 번호입니다. 인용이 없는 산출은 비어 있습니다."""

    history: tuple[Exchange, ...] = ()

    def to_label_input(self, claim: str, origins: Iterable[Origin]) -> LabelInput:
        """주장 하나의 과제 2 입력입니다. 인용은 주장이 나온 위치들의 인용을 합친 것입니다."""
        cited = {
            number
            for origin in origins
            for position in origin.positions
            for number in self.citations.get((origin.source_id, position), ())
        }
        return LabelInput(
            self.lane, self.scope, self.evidence, claim, tuple(sorted(cited)), self.history
        )


@dataclass(frozen=True, slots=True)
class RelationUnit:
    """관계 하나의 과제 4 입력과, 부르기 전에 걸러진 사유입니다."""

    unit_id: str
    subject: RelationInput | None
    """끝점이 관계 생성 입력에 없던 명제면 비어 있습니다. 판정하지 않고 해당 없음으로 셉니다."""

    rejected_by: tuple[str, ...] = ()
    """규칙 층(`accepts`·인용 범위·PROPOSED 인용)이 걸러낸 사유입니다. 있으면 판정자에게 보내지 않습니다."""


@dataclass(frozen=True, slots=True)
class SummaryLoss:
    """회의 요약 하나의 정보 손실 입력입니다. 기준 요약과 후보 요약 문장입니다."""

    reference: Statements | None
    """기준 요약입니다. 데이터셋에 없으면 비고, 그 사유가 `missing_reference` 에 있습니다."""

    sentences: tuple[Numbered, ...]
    """후보 요약의 문장입니다. 비었으면 빈 산출이라 기준 주장 전부가 빠짐입니다."""

    missing_reference: str = ""
    proposal_evidence: frozenset[int] = frozenset()
    """후보 요약의 입력 명제가 회수한 발화 번호입니다. 손실 원인을 명제 회수와 요약 단계로 가릅니다."""
