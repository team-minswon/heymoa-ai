"""heymoa-server 내부 조회 API 클라이언트.

계약: `heymoa-server.v2-draft.openapi.yml`의 `InternalAgentContext` 두 경로입니다.
둘 다 `X-Internal-Token` 공유 시크릿을 요구합니다 — 빠뜨리면 401입니다.

**모든 실패를 `ContextUnavailableError`로 좁힙니다.** httpx 예외가 그래프 밖까지 새면
`error` 이벤트의 코드를 정할 자리가 없어집니다.
"""

import httpx
from pydantic import BaseModel, Field

from heymoa_ai.domain.errors import ContextUnavailableError

__all__ = ["HttpContextClient", "NoteContext", "NoteSummary", "WorkspaceNote"]

HEADER = "X-Internal-Token"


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

    @property
    def in_progress(self) -> bool:
        return self.meetingStatus in ("IN_PROGRESS", "PAUSED")


class WorkspaceNote(BaseModel):
    noteId: str  # noqa: N815
    title: str = ""
    meetingStatus: str = ""  # noqa: N815
    createdAt: str = ""  # noqa: N815
    hasAnalysis: bool = False  # noqa: N815

    @property
    def has_analysis(self) -> bool:
        return self.hasAnalysis


class _Notes(BaseModel):
    notes: list[WorkspaceNote] = Field(default_factory=list)


class HttpContextClient:
    """`{success, data, error}` 봉투를 벗겨 `data`만 돌려줍니다."""

    def __init__(self, client: httpx.AsyncClient, token: str) -> None:
        self._client = client
        self._token = token

    async def note_context(self, note_id: str) -> NoteContext:
        data = await self._get(f"/internal/v1/notes/{note_id}/context")
        return NoteContext.model_validate(data)

    async def workspace_notes(self, workspace_id: str) -> list[WorkspaceNote]:
        data = await self._get(f"/internal/v1/workspaces/{workspace_id}/notes")
        return _Notes.model_validate(data).notes

    async def _get(self, path: str) -> object:
        try:
            response = await self._client.get(path, headers={HEADER: self._token})
            response.raise_for_status()
            body = response.json()
        except Exception as exc:
            # 네트워크 예외·상태 코드·JSON 깨짐을 한 자리에서 좁힙니다. 여기서 안 좁히면
            # 호출자마다 httpx를 import해야 하고 그러면 레이어 계약이 깨집니다.
            raise ContextUnavailableError(f"{path}: {exc}") from exc
        data = body.get("data") if isinstance(body, dict) else None
        if data is None:
            raise ContextUnavailableError(f"{path}: data가 비어 있습니다")
        return data
