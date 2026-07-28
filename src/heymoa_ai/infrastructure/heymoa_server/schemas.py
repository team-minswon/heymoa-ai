"""heymoa-server와 주고받는 wire 포맷입니다.

infrastructure는 presentation을 import할 수 없어서 여기 있습니다.
"""

from typing import Literal

from pydantic import BaseModel, Field

from heymoa_ai.domain.entities.analysis import AnalysisResult

__all__ = [
    "AnalysisError",
    "FailedCallback",
    "NoteContext",
    "NoteSummary",
    "SucceededCallback",
    "TranscriptLine",
    "WorkspaceNote",
    "WorkspaceNotes",
]

_MARKDOWN = "markdown입니다. server는 파싱 없이 그대로 저장하고 web이 렌더합니다"


class SucceededCallback(BaseModel):
    """분석 성공 callback 본문입니다."""

    analysisId: str = Field(description="요청받은 잡 id")  # noqa: N815 — 계약이 camelCase입니다
    status: Literal["SUCCEEDED"] = "SUCCEEDED"
    overview: str = Field(description=f"회의 개요. {_MARKDOWN}")
    actionItems: str = Field(  # noqa: N815
        description=f"action item 목록. 없으면 빈 문자열입니다. {_MARKDOWN}"
    )
    insights: str = Field(description=f"insight 목록. 없으면 빈 문자열입니다. {_MARKDOWN}")

    @classmethod
    def of(cls, analysis_id: str, result: AnalysisResult) -> "SucceededCallback":
        return cls(
            analysisId=analysis_id,
            overview=result.overview,
            actionItems=result.action_items,
            insights=result.insights,
        )


class AnalysisError(BaseModel):
    code: str = Field(
        description="기계 판독용 에러 코드 (LLM_PROVIDER_ERROR, TIMEOUT, INVALID_REQUEST)"
    )
    message: str = Field(description="사람이 읽는 설명")


class FailedCallback(BaseModel):
    """분석 실패 callback 본문입니다. 실패해도 server가 잡을 닫을 수 있게 반드시 보냅니다."""

    analysisId: str = Field(description="요청받은 잡 id")  # noqa: N815
    status: Literal["FAILED"] = "FAILED"
    error: AnalysisError


class TranscriptLine(BaseModel):
    """조회 응답의 전사 한 줄입니다.

    **`endMs`도 `speaker`도 없습니다.** 분석 payload(`TranscriptSegment`)와 다릅니다 —
    그쪽은 회의가 끝난 뒤의 확정 전사고 이쪽은 진행 중일 수 있는 조회 응답입니다.
    """

    text: str
    startMs: int = 0  # noqa: N815 — 계약이 camelCase입니다


class NoteSummary(BaseModel):
    """분석 결과 셋입니다. 회의가 진행 중이면 통째로 `null`로 옵니다."""

    overview: str = ""
    actionItems: str = ""  # noqa: N815
    insights: str = ""


class NoteContext(BaseModel):
    noteId: str  # noqa: N815
    title: str = ""
    meetingStatus: str = ""  # noqa: N815 — IN_PROGRESS | PAUSED | ENDED
    transcript: list[TranscriptLine] = Field(default_factory=list)
    analysis: NoteSummary | None = None


class WorkspaceNote(BaseModel):
    noteId: str  # noqa: N815
    title: str = ""
    meetingStatus: str = ""  # noqa: N815
    createdAt: str = ""  # noqa: N815
    hasAnalysis: bool = False  # noqa: N815


class WorkspaceNotes(BaseModel):
    notes: list[WorkspaceNote] = Field(default_factory=list)
