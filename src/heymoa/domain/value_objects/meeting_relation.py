from dataclasses import dataclass
from enum import StrEnum

from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["MeetingRelationKind", "RelationJudgment"]


# 방향과 판단 상태는 같은 관계 제안의 어휘이므로 함께 둡니다.
class MeetingRelationKind(StrEnum):
    EXECUTES = "EXECUTES"
    BACKGROUND = "BACKGROUND"
    RESOLVES = "RESOLVES"
    RESPONDS_TO = "RESPONDS_TO"
    EXPLAINS = "EXPLAINS"
    BELONGS_TO = "BELONGS_TO"
    REPORTS_PROGRESS = "REPORTS_PROGRESS"
    SUPPORTS_DECISION = "SUPPORTS_DECISION"

    def accepts(self, source: ProposalKind, target: ProposalKind) -> bool:
        return self.definition.accepts(source, target)

    @property
    def definition(self) -> "RelationDefinition":
        return _DEFINITIONS[self]


class RelationJudgment(StrEnum):
    PROPOSED = "PROPOSED"
    UNCERTAIN = "UNCERTAIN"


@dataclass(frozen=True, slots=True)
class RelationDefinition:
    label: str
    sources: frozenset[ProposalKind]
    targets: frozenset[ProposalKind]
    version: int = 1

    def accepts(self, source: ProposalKind, target: ProposalKind) -> bool:
        return source in self.sources and target in self.targets


# AI 소유 어휘입니다. 정의를 바꿀 때 version을 올리고 저장된 제안은 다시 해석하지 않습니다.
# RESOLVES v2 는 질문도 해결 대상으로 받습니다(원장의 resolves 링크와 같은 뜻). EXPLAINS 는
# 인사이트가 결정 밖(이슈의 원인, 질문의 답)에 닿는 유일한 길이라 안건 없는 회의에서 특히 씁니다.
_DEFINITIONS = {
    MeetingRelationKind.EXECUTES: RelationDefinition(
        "실행으로 구체화", frozenset({ProposalKind.DECISION}), frozenset({ProposalKind.ACTION_ITEM})
    ),
    MeetingRelationKind.BACKGROUND: RelationDefinition(
        "결정의 배경", frozenset({ProposalKind.ISSUE}), frozenset({ProposalKind.DECISION})
    ),
    MeetingRelationKind.RESOLVES: RelationDefinition(
        "해결 제안",
        frozenset({ProposalKind.DECISION}),
        frozenset({ProposalKind.ISSUE, ProposalKind.QUESTION}),
        version=2,
    ),
    MeetingRelationKind.EXPLAINS: RelationDefinition(
        "원인·답이 되는 관찰",
        frozenset({ProposalKind.INSIGHT}),
        frozenset({ProposalKind.ISSUE, ProposalKind.QUESTION}),
    ),
    MeetingRelationKind.RESPONDS_TO: RelationDefinition(
        "대응 실행", frozenset({ProposalKind.ISSUE}), frozenset({ProposalKind.ACTION_ITEM})
    ),
    MeetingRelationKind.BELONGS_TO: RelationDefinition(
        "안건 소속",
        frozenset(
            {
                ProposalKind.DECISION,
                ProposalKind.ACTION_ITEM,
                ProposalKind.ISSUE,
                ProposalKind.QUESTION,
                ProposalKind.STATUS_REPORT,
                ProposalKind.INSIGHT,
            }
        ),
        frozenset({ProposalKind.AGENDA}),
    ),
    MeetingRelationKind.REPORTS_PROGRESS: RelationDefinition(
        "진행 보고",
        frozenset({ProposalKind.STATUS_REPORT}),
        frozenset({ProposalKind.DECISION, ProposalKind.ACTION_ITEM, ProposalKind.ISSUE}),
    ),
    MeetingRelationKind.SUPPORTS_DECISION: RelationDefinition(
        "판단 근거", frozenset({ProposalKind.INSIGHT}), frozenset({ProposalKind.DECISION})
    ),
}
