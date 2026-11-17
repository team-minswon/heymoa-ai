"""채팅 요청의 wire 포맷.

`toolCredentials`는 이 파일이 마지막으로 문자열로 보는 자리입니다. 여기서 `ToolCredentialsDto`로
싸고 나면 state에도 `configurable`에도 안 들어갑니다.
"""

import logging
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from heymoa.application.dto.credentials import ToolCredentialsDto
from heymoa.domain.entities.chat import MAX_SCOPE_ITEMS, ChatTurn
from heymoa.domain.value_objects.chat.approval import ApprovalDecision
from heymoa.domain.value_objects.chat.note_state import NoteState
from heymoa.domain.value_objects.language import Language
from heymoa.presentation.schemas.base import Wire

__all__ = ["AgentChatAccepted", "AgentChatMessageRequest", "ResolveToolApprovalRequest"]

logger = logging.getLogger(__name__)


class NoteStateWire(Wire):
    """server 가 턴 시작 때 찍은 노트 상태입니다. 값은 server 계약의 이름 그대로 받습니다."""

    note_id: str = Field(min_length=1)
    meeting_status: str = Field(description="server 노트 응답의 `meetingStatus` 와 같은 값")
    analysis_flow_status: str = Field(
        description="server `MeetingAnalysisFlowResponse.status` 와 같은 값"
    )


class AgentChatMessageRequest(Wire):
    """유저 메시지 한 통입니다. 응답은 `202` 이고 프레임은 턴 스트림으로 나갑니다."""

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
    language: Language = Language.KO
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
    requested_by_user_id: str = Field(
        default="", description="메시지 입력자의 사용자 id(TSID). 승인 지식 조회의 조회 주체입니다"
    )
    turn_id: str = Field(
        default="", description="server 가 이 실행에 붙인 턴 id. 스트림 키이자 로그의 열쇠입니다"
    )
    """**비면 거절합니다.** 스트림 키를 못 만듭니다. 형식은 안 봅니다 — 우리가 이 값으로
    판단하는 것은 없고, eval 은 이 엔드포인트를 안 탑니다."""

    tool_credentials: dict[str, str] = Field(
        default_factory=dict, description="워크스페이스에 연동된 외부 도구의 단기 토큰"
    )
    """**로그에 싣지 않습니다.** 마스킹은 `ToolCredentialsDto.__repr__`이 합니다."""

    note_states: tuple[NoteStateWire, ...] = Field(
        default=(),
        max_length=MAX_SCOPE_ITEMS,
        description="턴 시작 때 찍은 범위 노트의 상태. 재개 요청도 같은 값을 싣습니다",
    )
    requested_at: AwareDatetime | None = Field(
        default=None,
        description="턴을 시작한 시각. 표시용 현지 시각이라 오프셋을 붙여 옵니다",
    )

    @model_validator(mode="after")
    def _require_keys(self) -> "AgentChatMessageRequest":
        """계약은 둘 다 optional로 두지만 우리는 없으면 못 돕니다.

        경계 판정(`WorkspaceNotes.allows`)이 워크스페이스로 이뤄집니다. 비면 남의 노트를
        막을 근거가 없어서, 열어두는 대신 거절합니다. 턴 id 는 스트림 키라 비면 쓸 자리가 없습니다.
        """
        if not self.workspace_id:
            raise ValueError("workspaceId가 비었다")
        if not self.turn_id:
            raise ValueError("turnId가 비었다")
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
            requested_by_user_id=self.requested_by_user_id,
            turn_id=self.turn_id,
            note_states=self._scoped_note_states(),
            requested_at=self.requested_at,
            language=self.language,
        )

    def _scoped_note_states(self) -> tuple[NoteState, ...]:
        """범위 밖 노트의 상태는 버리고, 같은 노트가 두 번 오면 처음 것만 씁니다.

        턴을 거절하면 상태 때문에 질문까지 못 받습니다.
        """
        first = {each.note_id: each for each in reversed(self.note_states)}
        scoped = tuple(
            NoteState(each.note_id, each.meeting_status, each.analysis_flow_status)
            for each in self.note_states
            if each.note_id in self.note_ids and first[each.note_id] is each
        )
        if outside := sum(1 for each in self.note_states if each.note_id not in self.note_ids):
            logger.warning(
                "범위 밖 노트의 상태를 버렸습니다: turn_id=%s count=%d", self.turn_id, outside
            )
        return scoped

    def credentials(self) -> ToolCredentialsDto:
        return ToolCredentialsDto(self.tool_credentials)


class ResolveToolApprovalRequest(AgentChatMessageRequest):
    """쓰기 도구를 실행할지 말지입니다. **나머지 절반은 같은 스트림 키에 이어 씁니다.**

    메시지 요청과 같은 것을 전부 받습니다. 1차 태스크가 이미 끝나서 붙잡아 둔 것이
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


class AgentChatAccepted(BaseModel):
    heartbeat_supported: bool = Field(alias="heartbeatSupported")
    heartbeat_token: UUID | None = Field(default=None, alias="heartbeatToken")

    @classmethod
    def from_token(cls, token: str | None) -> "AgentChatAccepted":
        """하트비트 토큰이 있을 때만 하트비트를 지원한다고 알립니다."""
        return cls(
            heartbeatSupported=token is not None,
            heartbeatToken=UUID(token) if token is not None else None,
        )
