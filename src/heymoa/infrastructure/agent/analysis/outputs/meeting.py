"""회의 관계·평가의 구조화 출력입니다.

관계는 종류별 목록이고 각 목록의 칸 이름이 곧 끝점의 종류와 방향입니다(APP-579). 모든 끝점 칸은
입력에 보인 라벨(`D1`)을 그대로 받습니다. 종류가 하나인 칸도 맨 번호(int)를 받지 않는 것은, 번호만
받으면 다른 종류의 번호를 넣어도 그 칸 종류의 표 밖 번호로만 보여 운영 로그에서 모델 착오와 번호
체계 어긋남을 가를 수 없었기 때문입니다(APP-732). 라벨이면 종류 글자가 남아 선별의 종류 검사가
잡습니다. 어느 칸이 어느 종류인지는 `SOURCE_KINDS`·`TARGET_KINDS` 가 domain 정의와 같은지 테스트가 봅니다.

enum 필드에 `Field(description=…)` 을 달지 않습니다 — `$ref` 옆 키워드는 게이트웨이의 strict
JSON schema 가 거절합니다. 설명은 클래스 docstring(object description)에 둡니다.
"""

import re
from collections.abc import Iterable
from typing import Annotated, ClassVar, get_args

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictInt, StrictStr

from heymoa.application.dto.meeting_analysis.result import (
    ContextDraft,
    EvaluationAxis,
    EvaluationDrafts,
    ObservationDraft,
    RelationDraft,
    RelationDrafts,
)
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind, RelationJudgment
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.agent.analysis.outputs.items import ItemListOutput

__all__ = ["RelationOutput", "EvaluationOutput", "LinkOutput", "ProposalLabel"]

# 구조화 출력의 모든 object는 추가 필드를 거절하고 모든 필드를 요구합니다.
STRICT = ConfigDict(extra="forbid")

_LEADING_LABEL = re.compile(r"\s*\[?([A-Za-z]\d+)\b")


def _leading_label(text: str) -> str:
    """모델이 라벨 뒤에 종류 이름이나 설명을 붙여 써도(`D1(결정): …`) 앞의 라벨만 넘깁니다."""
    found = _LEADING_LABEL.match(text)
    return found.group(1) if found else text


ProposalLabel = Annotated[StrictStr, AfterValidator(_leading_label)]
"""모델이 낸 명제 라벨입니다. 라벨로 시작하지 않는 글은 그대로 넘겨 선별이 거절하게 합니다."""

_LABEL = "종류 글자가 붙은 명제 라벨입니다. 예: D1(결정)·T2(할 일)·I1(이슈)·Q1(질문)·S1(현황)·N1(인사이트)"


class ContextOutput(BaseModel):
    model_config = STRICT
    proposal: ProposalLabel = Field(description=_LABEL)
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
        """끝점 라벨을 그대로 옮깁니다. 칸과 종류가 맞는지는 선별이 봅니다."""
        raise NotImplementedError

    def to_draft(self) -> RelationDraft:
        source, target = self.endpoints()
        return RelationDraft(
            self.KIND, source, target, self.judgment, self.reason, tuple(self.citations)
        )


class ExecutesOutput(LinkOutput):
    """실행으로 구체화: 결정 → 할 일."""

    KIND = MeetingRelationKind.EXECUTES
    SOURCE_KINDS = frozenset({ProposalKind.DECISION})
    TARGET_KINDS = frozenset({ProposalKind.ACTION_ITEM})
    decision: ProposalLabel = Field(description="결정 D# 의 라벨")
    action_item: ProposalLabel = Field(description="할 일 T# 의 라벨")

    def endpoints(self) -> tuple[str, str]:
        return self.decision, self.action_item


class BackgroundOutput(LinkOutput):
    """결정의 배경: 이슈 → 결정."""

    KIND = MeetingRelationKind.BACKGROUND
    SOURCE_KINDS = frozenset({ProposalKind.ISSUE})
    TARGET_KINDS = frozenset({ProposalKind.DECISION})
    issue: ProposalLabel = Field(description="이슈 I# 의 라벨")
    decision: ProposalLabel = Field(description="결정 D# 의 라벨")

    def endpoints(self) -> tuple[str, str]:
        return self.issue, self.decision


class ResolvesOutput(LinkOutput):
    """해결 제안: 결정 → 이슈·질문. 결정이 이슈를 해결하거나 질문에 답합니다."""

    KIND = MeetingRelationKind.RESOLVES
    SOURCE_KINDS = frozenset({ProposalKind.DECISION})
    TARGET_KINDS = frozenset({ProposalKind.ISSUE, ProposalKind.QUESTION})
    decision: ProposalLabel = Field(description="결정 D# 의 라벨")
    target: ProposalLabel = Field(description="해결하는 이슈 I# 또는 답하는 질문 Q# 의 라벨")

    def endpoints(self) -> tuple[str, str]:
        return self.decision, self.target


class ExplainsOutput(LinkOutput):
    """원인·답이 되는 관찰: 인사이트 → 이슈·질문. 발화에서 원인이나 답이 확인될 때만입니다."""

    KIND = MeetingRelationKind.EXPLAINS
    SOURCE_KINDS = frozenset({ProposalKind.INSIGHT})
    TARGET_KINDS = frozenset({ProposalKind.ISSUE, ProposalKind.QUESTION})
    insight: ProposalLabel = Field(description="인사이트 N# 의 라벨")
    target: ProposalLabel = Field(description="원인을 설명하는 이슈 I# 또는 답하는 질문 Q# 의 라벨")

    def endpoints(self) -> tuple[str, str]:
        return self.insight, self.target


class RespondsToOutput(LinkOutput):
    """대응 실행: 이슈 → 할 일."""

    KIND = MeetingRelationKind.RESPONDS_TO
    SOURCE_KINDS = frozenset({ProposalKind.ISSUE})
    TARGET_KINDS = frozenset({ProposalKind.ACTION_ITEM})
    issue: ProposalLabel = Field(description="이슈 I# 의 라벨")
    action_item: ProposalLabel = Field(description="할 일 T# 의 라벨")

    def endpoints(self) -> tuple[str, str]:
        return self.issue, self.action_item


class BelongsToOutput(LinkOutput):
    """안건 소속: 결정·할 일·이슈·질문·현황·인사이트 → 안건."""

    KIND = MeetingRelationKind.BELONGS_TO
    SOURCE_KINDS = frozenset(ProposalKind) - {ProposalKind.AGENDA}
    TARGET_KINDS = frozenset({ProposalKind.AGENDA})
    member: ProposalLabel = Field(description="안건에 속하는 명제. " + _LABEL)
    agenda: ProposalLabel = Field(description="안건 A# 의 라벨")

    def endpoints(self) -> tuple[str, str]:
        return self.member, self.agenda


class ReportsProgressOutput(LinkOutput):
    """진행 보고: 현황 → 결정·할 일·이슈."""

    KIND = MeetingRelationKind.REPORTS_PROGRESS
    SOURCE_KINDS = frozenset({ProposalKind.STATUS_REPORT})
    TARGET_KINDS = frozenset({ProposalKind.DECISION, ProposalKind.ACTION_ITEM, ProposalKind.ISSUE})
    status_report: ProposalLabel = Field(description="현황 S# 의 라벨")
    target: ProposalLabel = Field(
        description="진행을 보고하는 대상. 결정 D#·할 일 T#·이슈 I# 의 라벨"
    )

    def endpoints(self) -> tuple[str, str]:
        return self.status_report, self.target


class SupportsDecisionOutput(LinkOutput):
    """판단 근거: 인사이트 → 결정."""

    KIND = MeetingRelationKind.SUPPORTS_DECISION
    SOURCE_KINDS = frozenset({ProposalKind.INSIGHT})
    TARGET_KINDS = frozenset({ProposalKind.DECISION})
    insight: ProposalLabel = Field(description="인사이트 N# 의 라벨")
    decision: ProposalLabel = Field(description="결정 D# 의 라벨")

    def endpoints(self) -> tuple[str, str]:
        return self.insight, self.decision


class RelationOutput(ItemListOutput):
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
            tuple(_KIND_BY_FIELD.get(name) for name in self.rejected_fields()),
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

_KIND_BY_FIELD: dict[str, MeetingRelationKind] = {
    name: item.KIND
    for name, field in RelationOutput.model_fields.items()
    for item in get_args(field.annotation)
    if isinstance(item, type) and issubclass(item, LinkOutput)
}
"""스키마를 어겨 버린 관계가 어느 종류의 목록에 있었는지입니다. 맥락 설명 목록은 없습니다."""


class ObservationOutput(BaseModel):
    model_config = STRICT
    axis: EvaluationAxis
    observation: str
    suggestion: str
    proposals: list[ProposalLabel] = Field(description=_LABEL)
    citations: list[StrictInt]


class EvaluationOutput(ItemListOutput):
    model_config = STRICT
    observations: list[ObservationOutput]
    scope: str
    criteria: str
    unavailable_reason: str | None

    def to_drafts(self) -> EvaluationDrafts:
        """라벨·번호 그대로 옮깁니다. 해석과 선별은 application 의 `screen_evaluation` 몫입니다."""
        return EvaluationDrafts(
            tuple(
                ObservationDraft(
                    item.axis,
                    item.observation,
                    item.suggestion,
                    tuple(item.proposals),
                    tuple(item.citations),
                )
                for item in self.observations
            ),
            self.scope,
            self.criteria,
            self.unavailable_reason,
            len(self.rejected_fields()),
        )
