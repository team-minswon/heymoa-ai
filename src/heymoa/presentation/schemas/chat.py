"""채팅 요청의 wire 포맷.

`toolCredentials`는 이 파일이 마지막으로 문자열로 보는 자리입니다. 여기서 `ToolCredentials`로
싸고 나면 state에도 `configurable`에도 안 들어갑니다.
"""

from pydantic import ConfigDict, Field, model_validator

from heymoa.application.dto.credentials import ToolCredentials
from heymoa.domain.entities.chat import ChatKind, ChatScope, ChatTurn
from heymoa.domain.value_objects.approval import ApprovalDecision
from heymoa.presentation.schemas.base import Wire

__all__ = ["AgentChatMessageRequest", "ResolveToolApprovalRequest"]


class AgentChatMessageRequest(Wire):
    """유저 메시지 한 통입니다. 응답은 SSE로 나갑니다."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "message": "지난주 배포 얘기 정리해 줘",
                    "scope": "note",
                    "chatKind": "shared",
                    "workspaceId": "01JWORKSPACE1",
                    "noteId": "01JKLMNOPQRST",
                    "requestedBy": "민수",
                    "toolCredentials": {"linear": "lin_api_..."},
                }
            ]
        }
    )

    message: str = Field(min_length=1, description="유저 메시지. 빈 문자열은 물어본 것이 없습니다")
    scope: ChatScope = Field(description="컨텍스트 범위. note면 그 노트를 통째로 싣습니다")
    chat_kind: ChatKind = Field(
        default=ChatKind.PERSONAL,
        description="개인 챗봇인가 노트 공유 챗봇인가. scope만으로는 갈리지 않습니다",
    )
    """optional이고 기본값이 `personal`입니다. 공유 챗봇이 붙기 전까지 개인 챗봇만 오므로,
    필수로 하면 지금 도는 요청이 깨집니다."""

    workspace_id: str = Field(default="", description="도구 자격 증명의 소속 확인용으로 옵니다")
    note_id: str | None = Field(default=None, description="scope=note일 때 필수입니다")
    requested_by: str = Field(default="", description="메시지 입력자 표시 이름")
    tool_credentials: dict[str, str] = Field(
        default_factory=dict, description="워크스페이스에 연동된 외부 도구의 단기 토큰"
    )
    """**로그에 싣지 않습니다.** 마스킹은 `ToolCredentials.__repr__`이 합니다."""

    @model_validator(mode="after")
    def _require_workspace(self) -> "AgentChatMessageRequest":
        """계약은 optional로 두지만 우리는 없으면 못 돕니다.

        경계 판정(`WorkspaceNotes.allows`)이 이 값으로 이뤄집니다. 비면 남의 노트를
        막을 근거가 없어서, 열어두는 대신 거절합니다.
        """
        if not self.workspace_id:
            raise ValueError("workspaceId가 비었다")
        return self

    def to_turn(self, chat_id: str) -> ChatTurn:
        """`scope`와 `noteId`의 짝은 `ChatTurn`이 봅니다. 판정이 두 곳에 있으면 갈라집니다."""
        return ChatTurn(
            chat_id=chat_id,
            message=self.message,
            scope=self.scope,
            workspace_id=self.workspace_id,
            chat_kind=self.chat_kind,
            note_id=self.note_id,
            requested_by=self.requested_by,
        )

    def credentials(self) -> ToolCredentials:
        return ToolCredentials(self.tool_credentials)


class ResolveToolApprovalRequest(Wire):
    """쓰기 도구를 실행할지 말지입니다. 기다리는 스트림을 깨웁니다."""

    model_config = ConfigDict(json_schema_extra={"examples": [{"decision": "APPROVED"}]})

    decision: ApprovalDecision
