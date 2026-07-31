"""계약의 wire 모델. 계약 하나가 파일 하나입니다.

우리 어휘와 계약을 여기서만 맞춥니다. 안쪽 레이어는 camelCase도 SSE도 모릅니다.
"""

from heymoa.presentation.schemas.analysis import (
    AnalysisAcceptedResponse,
    CreateAnalysisRequest,
    TranscriptSegmentIn,
)
from heymoa.presentation.schemas.base import Wire
from heymoa.presentation.schemas.chat import (
    AgentChatMessageRequest,
    ResolveToolApprovalRequest,
)
from heymoa.presentation.schemas.errors import ErrorResponse
from heymoa.presentation.schemas.events import EVENT_WIRES, AnyChatEvent, ChatEvent, to_wire

__all__ = [
    "EVENT_WIRES",
    "AgentChatMessageRequest",
    "AnalysisAcceptedResponse",
    "AnyChatEvent",
    "ChatEvent",
    "CreateAnalysisRequest",
    "ErrorResponse",
    "ResolveToolApprovalRequest",
    "TranscriptSegmentIn",
    "Wire",
    "to_wire",
]
