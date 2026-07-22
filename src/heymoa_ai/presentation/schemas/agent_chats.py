"""server → 우리 채팅 요청의 wire 포맷.

**전사가 여기 없습니다.** payload 비대를 막으려고 계약이 그렇게 정했고, 대신 우리가
내부 조회 API로 매 턴 당겨갑니다.
"""

from typing import Literal

from pydantic import Field

from heymoa_ai.domain.entities.chat import ChatTurn
from heymoa_ai.presentation.schemas.base import Wire

__all__ = ["AgentChatMessageRequest"]


class AgentChatMessageRequest(Wire):
    model_config = Wire.model_config | {
        "json_schema_extra": {
            "examples": [
                {
                    "message": "오늘 회의 액션아이템만 정리해 주세요",
                    "scope": "note",
                    "chatKind": "personal",
                    "workspaceId": "0WS1234567890",
                    "noteId": "0HZX2K7M9Q4AF",
                    "requestedBy": "이민형",
                    "toolCredentials": {},
                }
            ]
        }
    }

    message: str = Field(min_length=1, description="유저 메시지")
    scope: Literal["workspace", "note"] = Field(description="컨텍스트 범위")
    chatKind: Literal["personal", "shared"] = Field(  # noqa: N815 — 계약이 camelCase입니다
        default="personal",
        description=(
            "개인 챗봇인가 노트 공유 챗봇인가. **지금은 받기만 합니다** — "
            "`meeting` profile은 APP-79입니다. 안 받으면 요청이 400으로 떨어져서 받습니다"
        ),
    )
    workspaceId: str = Field(description="도구 자격 증명의 소속 확인용. 항상 옵니다")  # noqa: N815
    noteId: str | None = Field(default=None, description="scope=note일 때 필수입니다")  # noqa: N815
    requestedBy: str = Field(default="", description="메시지 입력자 표시 이름")  # noqa: N815
    toolCredentials: dict[str, str] = Field(  # noqa: N815
        default_factory=dict,
        description="외부 도구의 단기 토큰. 요청 스코프에만 삽니다 — 저장·로깅 금지입니다",
    )

    def to_turn(self, chat_id: str) -> ChatTurn:
        return ChatTurn(
            chat_id=chat_id,
            message=self.message,
            scope=self.scope,
            chat_kind=self.chatKind,
            workspace_id=self.workspaceId,
            note_id=self.noteId,
            requested_by=self.requestedBy,
            credentials=self.toolCredentials,
        )
