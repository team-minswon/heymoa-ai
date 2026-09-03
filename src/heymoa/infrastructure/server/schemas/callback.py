"""분석 callback 계약의 wire 모델. 노트 조회와 다른 이유로 바뀐다."""

from collections.abc import Iterable
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import WithJsonSchema

from heymoa.domain.entities.analysis import MAX_EVIDENCE, AnalysisResult
from heymoa.infrastructure.server.schemas.base import ServerBody

__all__ = [
    "KIND_OF",
    "require_publishable_sections",
    "AnalysisErrorBody",
    "AnalysisSectionBody",
    "FailedCallback",
    "MeetingItemBody",
    "MeetingItemKind",
    "SourceCandidateBody",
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


def require_publishable_sections(section_keys: Iterable[str]) -> None:
    """정책의 섹션이 전부 callback 으로 나갈 수 있는지 기동 때 확인합니다.

    `sections.yml` 에 섹션을 더하면 그래프는 돌고 `_complete` 는 요구하는데, 이 표에 없으면
    callback 이 조용히 버립니다. 그 결합을 여기서 소리 나게 만듭니다.

    Raises:
        ValueError: 표와 정책의 섹션 키 집합이 다를 때.
    """
    declared = set(section_keys)
    if declared != set(KIND_OF):
        raise ValueError(
            f"callback kind 표와 섹션 정책이 다릅니다: 정책={sorted(declared)} 표={sorted(KIND_OF)}"
        )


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


class SourceCandidateBody(ServerBody):
    """이 항목이 채택한 회의 중 후보입니다.

    **비어 있는 것이 정상입니다.** 종료 분석은 전사를 그대로 읽으므로 원장이 못 잡은 것을
    잡고, 그때는 채택한 후보가 없습니다.
    """

    candidate_id: Annotated[
        str, WithJsonSchema({"type": "string", "minLength": 1, "maxLength": 32})
    ]
    revision: Annotated[int, WithJsonSchema({"type": "integer", "minimum": 1})]


class MeetingItemBody(ServerBody):
    content: Content
    evidence: Evidence
    source_candidates: list[SourceCandidateBody] | None = None
    """이 항목이 채택한 원장 후보입니다. **채택이 없으면 이 키가 통째로 빠집니다.**

    비었을 때 키를 보내지 않는 것이 배포 순서를 지켜 줍니다 — 이 키는 원장을 실제로 읽은
    실행에서만 생기고, 원장은 heymoa-server가 보내야 오므로 **server가 준비되기 전에는
    나갈 수가 없습니다.** 받는 쪽이 모르는 필드에 엄격해도 안전합니다.
    """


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
                        MeetingItemBody(
                            content=item.content,
                            evidence=list(item.evidence),
                            source_candidates=[
                                SourceCandidateBody(
                                    candidate_id=source.candidate_id, revision=source.revision
                                )
                                for source in item.source_candidates
                            ]
                            or None,
                        )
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
