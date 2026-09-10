"""회의 관계·평가의 구조화 출력입니다.

관계는 종류별 목록이고 각 목록의 칸 이름이 곧 끝점의 종류와 방향입니다. `executes` 의 `decision`·
`action_item` 처럼 종류가 하나인 칸은 그 종류 표의 번호(int)를 받고, 여러 종류를 받는 칸(`member`·
`target`)은 종류 글자가 붙은 라벨(`D1`)을 받습니다. 그래서 방향이 뒤집힌 관계, 종류가 맞지 않는
끝점, 잘못 옮겨 적은 revision 이 출력에 존재하지 않습니다(APP-579). 어느 칸이 어느 종류인지는
`SOURCE_KINDS`·`TARGET_KINDS` 가 domain 정의와 같은지 테스트가 봅니다.

enum 필드에 `Field(description=…)` 을 달지 않습니다 — `$ref` 옆 키워드는 게이트웨이의 strict
JSON schema 가 거절합니다. 설명은 클래스 docstring(object description)에 둡니다.
"""

from collections.abc import Iterable
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr

from heymoa.application.dto.meeting_analysis.input import MeetingInput
from heymoa.application.dto.meeting_analysis.result import (
    ContextDraft,
    EvaluationAxis,
    EvaluationObservation,
    EvaluationResult,
    RelationDraft,
    RelationDrafts,
)
from heymoa.application.services.meeting_references import (
    KIND_PREFIXES,
    resolve_citations,
    resolve_label,
)
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind, RelationJudgment
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["RelationOutput", "EvaluationOutput", "LinkOutput"]

# 구조화 출력의 모든 object는 추가 필드를 거절하고 모든 필드를 요구합니다.
STRICT = ConfigDict(extra="forbid")

_LABEL = "종류 글자가 붙은 명제 라벨입니다. 예: D1(결정)·T2(할 일)·I1(이슈)·Q1(질문)·S1(현황)·N1(인사이트)"


class ContextOutput(BaseModel):
    model_config = STRICT
    proposal: StrictStr = Field(description=_LABEL)
    explanation: str
    citations: list[StrictInt]
    judgment: RelationJudgment


class LinkOutput(BaseModel):
    """관계 하나의 공통 부분입니다. 끝점 칸은 종류별 하위 클래스가 정합니다."""

    model_config = STRICT
    KIND: ClassVar[MeetingRelationKind]
    SOURCE_KINDS: ClassVar[frozenset[ProposalKind]]
    TARGET_KINDS: ClassVar[frozenset[ProposalKind]]
    judgment: RelationJudgment
    reason: str
    citations: list[StrictInt]

    def endpoints(self) -> tuple[str, str]:
        """끝점 라벨입니다. 종류가 하나인 칸은 번호에 종류 글자를 붙이고, 라벨 칸은 그대로 옮깁니다."""
        raise NotImplementedError

    def to_draft(self) -> RelationDraft:
        source, target = self.endpoints()
        return RelationDraft(
            self.KIND, source, target, self.judgment, self.reason, tuple(self.citations)
        )


def _label(kind: ProposalKind, number: int) -> str:
    return f"{KIND_PREFIXES[kind]}{number}"


class ExecutesOutput(LinkOutput):
    """실행으로 구체화: 결정 → 할 일."""

    KIND = MeetingRelationKind.EXECUTES
    SOURCE_KINDS = frozenset({ProposalKind.DECISION})
    TARGET_KINDS = frozenset({ProposalKind.ACTION_ITEM})
    decision: StrictInt = Field(description="결정 D# 의 번호")
    action_item: StrictInt = Field(description="할 일 T# 의 번호")

    def endpoints(self) -> tuple[str, str]:
        return _label(ProposalKind.DECISION, self.decision), _label(
            ProposalKind.ACTION_ITEM, self.action_item
        )


class BackgroundOutput(LinkOutput):
    """결정의 배경: 이슈 → 결정."""

    KIND = MeetingRelationKind.BACKGROUND
    SOURCE_KINDS = frozenset({ProposalKind.ISSUE})
    TARGET_KINDS = frozenset({ProposalKind.DECISION})
    issue: StrictInt = Field(description="이슈 I# 의 번호")
    decision: StrictInt = Field(description="결정 D# 의 번호")

    def endpoints(self) -> tuple[str, str]:
        return _label(ProposalKind.ISSUE, self.issue), _label(ProposalKind.DECISION, self.decision)


class ResolvesOutput(LinkOutput):
    """해결 제안: 결정 → 이슈·질문. 결정이 이슈를 해결하거나 질문에 답합니다."""

    KIND = MeetingRelationKind.RESOLVES
    SOURCE_KINDS = frozenset({ProposalKind.DECISION})
    TARGET_KINDS = frozenset({ProposalKind.ISSUE, ProposalKind.QUESTION})
    decision: StrictInt = Field(description="결정 D# 의 번호")
    target: StrictStr = Field(description="해결하는 이슈 I# 또는 답하는 질문 Q# 의 라벨")

    def endpoints(self) -> tuple[str, str]:
        return _label(ProposalKind.DECISION, self.decision), self.target


class ExplainsOutput(LinkOutput):
    """원인·답이 되는 관찰: 인사이트 → 이슈·질문. 발화에서 원인이나 답이 확인될 때만입니다."""

    KIND = MeetingRelationKind.EXPLAINS
    SOURCE_KINDS = frozenset({ProposalKind.INSIGHT})
    TARGET_KINDS = frozenset({ProposalKind.ISSUE, ProposalKind.QUESTION})
    insight: StrictInt = Field(description="인사이트 N# 의 번호")
    target: StrictStr = Field(description="원인을 설명하는 이슈 I# 또는 답하는 질문 Q# 의 라벨")

    def endpoints(self) -> tuple[str, str]:
        return _label(ProposalKind.INSIGHT, self.insight), self.target


class RespondsToOutput(LinkOutput):
    """대응 실행: 이슈 → 할 일."""

    KIND = MeetingRelationKind.RESPONDS_TO
    SOURCE_KINDS = frozenset({ProposalKind.ISSUE})
    TARGET_KINDS = frozenset({ProposalKind.ACTION_ITEM})
    issue: StrictInt = Field(description="이슈 I# 의 번호")
    action_item: StrictInt = Field(description="할 일 T# 의 번호")

    def endpoints(self) -> tuple[str, str]:
        return _label(ProposalKind.ISSUE, self.issue), _label(
            ProposalKind.ACTION_ITEM, self.action_item
        )


class BelongsToOutput(LinkOutput):
    """안건 소속: 결정·할 일·이슈·질문·현황·인사이트 → 안건."""

    KIND = MeetingRelationKind.BELONGS_TO
    SOURCE_KINDS = frozenset(ProposalKind) - {ProposalKind.AGENDA}
    TARGET_KINDS = frozenset({ProposalKind.AGENDA})
    member: StrictStr = Field(description="안건에 속하는 명제. " + _LABEL)
    agenda: StrictInt = Field(description="안건 A# 의 번호")

    def endpoints(self) -> tuple[str, str]:
        return self.member, _label(ProposalKind.AGENDA, self.agenda)


class ReportsProgressOutput(LinkOutput):
    """진행 보고: 현황 → 결정·할 일·이슈."""

    KIND = MeetingRelationKind.REPORTS_PROGRESS
    SOURCE_KINDS = frozenset({ProposalKind.STATUS_REPORT})
    TARGET_KINDS = frozenset({ProposalKind.DECISION, ProposalKind.ACTION_ITEM, ProposalKind.ISSUE})
    status_report: StrictInt = Field(description="현황 S# 의 번호")
    target: StrictStr = Field(description="진행을 보고하는 대상. 결정 D#·할 일 T#·이슈 I# 의 라벨")

    def endpoints(self) -> tuple[str, str]:
        return _label(ProposalKind.STATUS_REPORT, self.status_report), self.target


class SupportsDecisionOutput(LinkOutput):
    """판단 근거: 인사이트 → 결정."""

    KIND = MeetingRelationKind.SUPPORTS_DECISION
    SOURCE_KINDS = frozenset({ProposalKind.INSIGHT})
    TARGET_KINDS = frozenset({ProposalKind.DECISION})
    insight: StrictInt = Field(description="인사이트 N# 의 번호")
    decision: StrictInt = Field(description="결정 D# 의 번호")

    def endpoints(self) -> tuple[str, str]:
        return _label(ProposalKind.INSIGHT, self.insight), _label(
            ProposalKind.DECISION, self.decision
        )


class RelationOutput(BaseModel):
    """회의 안 관계 제안입니다. 관계는 종류별 목록에 넣고, 없는 종류는 빈 목록입니다."""

    model_config = STRICT
    contexts: list[ContextOutput]
    executes: list[ExecutesOutput]
    background: list[BackgroundOutput]
    resolves: list[ResolvesOutput]
    responds_to: list[RespondsToOutput]
    explains: list[ExplainsOutput]
    belongs_to: list[BelongsToOutput]
    reports_progress: list[ReportsProgressOutput]
    supports_decision: list[SupportsDecisionOutput]

    def links(self) -> Iterable[LinkOutput]:
        yield from self.executes
        yield from self.background
        yield from self.resolves
        yield from self.responds_to
        yield from self.explains
        yield from self.belongs_to
        yield from self.reports_progress
        yield from self.supports_decision

    def to_drafts(self) -> RelationDrafts:
        """라벨 그대로 옮깁니다. 해석과 선별은 application 의 `screen_relations` 몫입니다."""
        return RelationDrafts(
            tuple(
                ContextDraft(item.proposal, item.explanation, tuple(item.citations), item.judgment)
                for item in self.contexts
            ),
            tuple(item.to_draft() for item in self.links()),
        )


LINK_OUTPUTS: tuple[type[LinkOutput], ...] = (
    ExecutesOutput,
    BackgroundOutput,
    ResolvesOutput,
    RespondsToOutput,
    ExplainsOutput,
    BelongsToOutput,
    ReportsProgressOutput,
    SupportsDecisionOutput,
)
"""관계 종류 하나에 출력 클래스 하나입니다. domain 정의와 어긋나면 테스트가 잡습니다."""


class ObservationOutput(BaseModel):
    model_config = STRICT
    axis: EvaluationAxis
    observation: str
    suggestion: str
    proposals: list[StrictStr] = Field(description=_LABEL)
    citations: list[StrictInt]


class EvaluationOutput(BaseModel):
    model_config = STRICT
    observations: list[ObservationOutput]
    scope: str
    criteria: str
    unavailable_reason: str | None

    def to_result(self, inputs: MeetingInput) -> EvaluationResult:
        return EvaluationResult(
            tuple(
                EvaluationObservation(
                    item.axis,
                    item.observation,
                    item.suggestion,
                    tuple(resolve_label(inputs, label) for label in item.proposals),
                    resolve_citations(inputs, tuple(item.citations)),
                )
                for item in self.observations
            ),
            self.scope,
            self.criteria,
            self.unavailable_reason,
        )
