"""heymoa-server 내부 조회 API 클라이언트.

계약: `heymoa-server.v2-draft.openapi.yml`의 `InternalAgentContext` 두 경로입니다.
둘 다 `X-Internal-Token` 공유 시크릿을 요구합니다 — 빠뜨리면 401입니다.

**모든 실패를 `ContextUnavailableError`로 좁힙니다.** httpx 예외가 그래프 밖까지 새면
`error` 이벤트의 코드를 정할 자리가 없어집니다.
"""

from typing import TypeVar

import httpx
from pydantic import BaseModel, Field

from heymoa_ai.domain.errors import ContextUnavailableError

__all__ = ["HttpContextClient", "NoteContext", "NoteSummary", "WorkspaceNote"]

HEADER = "X-Internal-Token"

T = TypeVar("T", bound=BaseModel)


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


class _Notes(BaseModel):
    notes: list[WorkspaceNote] = Field(default_factory=list)


class HttpContextClient:
    """`{success, data, error}` 봉투를 벗겨 `data`만 돌려줍니다."""

    def __init__(self, client: httpx.AsyncClient, token: str) -> None:
        self._client = client
        self._token = token

    async def note_context(self, note_id: str) -> NoteContext:
        return await self._get(f"/internal/v1/notes/{note_id}/context", NoteContext)

    async def workspace_notes(self, workspace_id: str) -> list[WorkspaceNote]:
        return (await self._get(f"/internal/v1/workspaces/{workspace_id}/notes", _Notes)).notes

    async def _get(self, path: str, model: type[T]) -> T:
        """**모델 검증도 이 경계 안에 있어야 합니다.**

        밖에 두면 server가 200과 함께 모양이 깨진 `data`를 줬을 때 `ValidationError`가
        그대로 새서, 컨텍스트 문제가 `LLM_PROVIDER_ERROR`로 기록됩니다.
        네트워크·상태 코드·JSON·스키마를 전부 한 자리에서 좁힙니다 — 호출자마다
        httpx나 pydantic 예외를 알아야 하면 레이어 계약도 같이 깨집니다.
        """
        try:
            response = await self._client.get(path, headers={HEADER: self._token})
            response.raise_for_status()
            body = response.json()
            data = body.get("data") if isinstance(body, dict) else None
            if data is None:
                raise ContextUnavailableError(f"{path}: data가 비어 있습니다")
            return model.model_validate(data)
        except ContextUnavailableError:
            raise
        except Exception as exc:
            # **예외 원문을 메시지에 넣지 않습니다.** `ValidationError`의 문자열에는 검증에
            # 실패한 `data`(= 전사 본문)가 통째로 담깁니다. 이 메시지가 `graph.py`의
            # 서비스 로그로 흘러서 회의 녹취가 일반 로그에 섞입니다. 원인은 `__cause__`에만.
            raise ContextUnavailableError(f"{path}: {type(exc).__name__}") from exc
