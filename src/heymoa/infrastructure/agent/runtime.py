"""LangGraph runtime context. 여기 담긴 것은 checkpoint에 남지 않습니다.

크리덴셜이 이 길로만 흐릅니다. state는 물론 configurable에 문자열로 넣어도
checkpoint metadata에 영속화됩니다.
"""

from dataclasses import dataclass

from heymoa.application.dto.credentials import ToolCredentials
from heymoa.application.interfaces.context import ContextSource
from heymoa.domain.entities.chat import ChatTurn

__all__ = ["AgentContext"]


@dataclass(frozen=True, slots=True)
class AgentContext:
    """턴마다 새로 만듭니다. 여기 있는 값은 모델이 정할 수 없습니다."""

    turn: ChatTurn
    credentials: ToolCredentials
    sources: ContextSource
    """이 턴 동안 쓰는 조회 창구입니다. 턴이 끝나면 같이 버려집니다."""

    exclude_note_id: str | None = None
    """검색에서 뺄 노트입니다. 컨텍스트가 이미 통째로 들고 있는 노트를 다시 찾으면
    근거가 두 벌이 됩니다. 도구 인자로 두면 모델이 뒤집을 수 있어 여기 있습니다."""
