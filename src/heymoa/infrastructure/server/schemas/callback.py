"""분석 callback 계약의 wire 모델. 노트 조회와 다른 이유로 바뀐다."""

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import WithJsonSchema

from heymoa.domain.entities.analysis import MAX_EVIDENCE, AnalysisResult
from heymoa.infrastructure.server.schemas.base import ServerBody

__all__ = [
    "KIND_OF",
    "AnalysisErrorBody",
    "AnalysisSectionBody",
    "FailedCallback",
    "MeetingItemBody",
    "MeetingItemKind",
    "SucceededCallback",
]


class MeetingItemKind(StrEnum):
    OVERVIEW = "OVERVIEW"
    ACTION_ITEM = "ACTION_ITEM"
    DECISION = "DECISION"


KIND_OF = {
    "overview": MeetingItemKind.OVERVIEW,
    "action_items": MeetingItemKind.ACTION_ITEM,
    "decisions": MeetingItemKind.DECISION,
}
"""섹션 키(`sections.yml`) → 계약의 kind이고, **순서가 곧 발신 순서**다.

키를 대문자로 바꾸는 규칙이 아니라 표다. `action_items`가 `ACTION_ITEM`으로 가고,
`decisions`는 계약이 `DECISION`으로 정했다.
"""

Content = Annotated[str, WithJsonSchema({"type": "string", "minLength": 1})]

Evidence = Annotated[
    list[str],
    WithJsonSchema(
        {
            "type": "array",
            "maxItems": MAX_EVIDENCE,
            "items": {"type": "string", "minLength": 1, "maxLength": 32},
        }
    ),
]
"""발행하는 스키마는 계약대로 엄격하고 런타임은 관대하다. 그 비대칭이 의도다.

**여기서 거절하지 않는다.** 검증으로 걸면 항목 하나가 callback 전체를 막아 분석이
통째로 유실된다. 상한을 지키는 것은 `MeetingItem`이 만들어질 때 자르는 것이고,
저장의 상한은 heymoa-server가 따로 지킨다.
"""


class MeetingItemBody(ServerBody):
    content: Content
    evidence: Evidence


class AnalysisSectionBody(ServerBody):
    kind: MeetingItemKind
    items: list[MeetingItemBody]


class SucceededCallback(ServerBody):
    analysis_id: str
    status: Literal["SUCCEEDED"] = "SUCCEEDED"
    sections: list[AnalysisSectionBody]

    @classmethod
    def of(cls, analysis_id: str, result: AnalysisResult) -> "SucceededCallback":
        """**세 kind가 늘 나갑니다.** 뽑을 것이 없던 섹션은 `items`가 빈 배열이고,
        kind가 통째로 빠진 것을 계약은 분석 실패로 읽습니다."""
        return cls(
            analysis_id=analysis_id,
            sections=[
                AnalysisSectionBody(
                    kind=kind,
                    items=[
                        MeetingItemBody(content=item.content, evidence=list(item.evidence))
                        for item in result.sections.get(key, ())
                    ],
                )
                for key, kind in KIND_OF.items()
            ],
        )


class AnalysisErrorBody(ServerBody):
    code: str
    message: str


class FailedCallback(ServerBody):
    analysis_id: str
    status: Literal["FAILED"] = "FAILED"
    error: AnalysisErrorBody
