"""채팅 요청의 wire 포맷.

`toolCredentials`는 이 파일이 마지막으로 문자열로 보는 자리입니다. 여기서 `ToolCredentials`로
싸고 나면 state에도 `configurable`에도 안 들어갑니다.
"""

from pydantic import ConfigDict, Field, model_validator

from heymoa.application.dto.credentials import ToolCredentials
from heymoa.domain.entities.chat import MAX_SCOPE_ITEMS, ChatTurn
from heymoa.domain.value_objects.approval import ApprovalDecision
from heymoa.presentation.schemas.base import Wire

__all__ = ["AgentChatMessageRequest", "ResolveToolApprovalRequest"]


class AgentChatMessageRequest(Wire):
    """유저 메시지 한 통입니다. 응답은 SSE로 나갑니다."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "message": "두 회의에서 출시일 얘기가 어떻게 달라졌어?",
                    "workspaceId": "01JWORKSPACE1",
                    "noteIds": ["01JKLMNOPQRST", "01JKLMNOPQRSU"],
                    "projectIds": [],
                    "requestedBy": "민수",
                    "turnId": "0K9TURN000001",
                    "toolCredentials": {"linear": "lin_api_..."},
                }
            ]
        }
    )

    message: str = Field(min_length=1, description="유저 메시지. 빈 문자열은 물어본 것이 없습니다")
    workspace_id: str = Field(default="", description="도구 자격 증명의 소속 확인용으로 옵니다")
    note_ids: tuple[str, ...] = Field(
        default=(),
        max_length=MAX_SCOPE_ITEMS,
        description="이 턴에 볼 회의록. 비면 워크스페이스 전체가 범위입니다",
    )
    """**경계가 아니라 힌트입니다.** 먼저 여기를 보고, 없으면 워크스페이스 안에서 더 찾습니다.
    넓힌 것은 `message_end.refs` 에 서서 드러납니다 — 못 넘는 선은 워크스페이스 하나입니다."""

    project_ids: tuple[str, ...] = Field(
        default=(),
        max_length=MAX_SCOPE_ITEMS,
        description="이 턴에 볼 프로젝트. 펼치지 않고 그 안에서 찾습니다",
    )
    requested_by: str = Field(default="", description="메시지 입력자 표시 이름")
    turn_id: str = Field(
        default="", description="server 가 이 실행에 붙인 턴 id. 로그와 trace 를 잇습니다"
    )
    """**검사하지 않습니다.** eval 이 server 없이 부르는 경로가 있어서 비는 것이 정상입니다.
    형식을 못 박으면 그쪽이 전부 400이 되고, 우리가 이 값으로 판단하는 것은 없습니다."""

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
        """상한 검사는 `ChatTurn`이 합니다. 판정이 두 곳에 있으면 갈라집니다."""
        return ChatTurn(
            chat_id=chat_id,
            message=self.message,
            workspace_id=self.workspace_id,
            note_ids=self.note_ids,
            project_ids=self.project_ids,
            requested_by=self.requested_by,
            turn_id=self.turn_id,
        )

    def credentials(self) -> ToolCredentials:
        return ToolCredentials(self.tool_credentials)


class ResolveToolApprovalRequest(AgentChatMessageRequest):
    """쓰기 도구를 실행할지 말지입니다. **응답은 이어지는 SSE 스트림입니다.**

    메시지 요청과 같은 것을 전부 받습니다. 1차 스트림이 이미 끝나서 붙잡아 둔 것이
    하나도 없기 때문입니다 — 범위도 자격 증명도 이 요청이 다시 실어 와야 합니다.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "decision": "APPROVED",
                    "message": "이거 Linear 이슈로 만들어 줘",
                    "workspaceId": "01JWORKSPACE1",
                    "noteIds": ["01JKLMNOPQRST"],
                    "projectIds": [],
                    "requestedBy": "민수",
                    "turnId": "0K9TURN000001",
                    "toolCredentials": {"linear": "lin_api_..."},
                }
            ]
        }
    )

    decision: ApprovalDecision
