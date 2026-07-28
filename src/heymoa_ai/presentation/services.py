"""라우트가 요청마다 쓰는 것들.

**앱 수명 동안 하나씩만 있습니다.** 자원(엔진·풀·HTTP 클라이언트)은 여기 안 담습니다.
그건 `di.compose`가 열고 닫는 것이고, 라우트는 그 존재를 알 필요가 없습니다.
"""

from dataclasses import dataclass

from heymoa_ai.application.ports.queue import AnalysisQueue
from heymoa_ai.application.use_cases.send_chat_message import SendChatMessage
from heymoa_ai.domain.ports.chat import ApprovalRegistry
from heymoa_ai.infrastructure.config import ServerSettings

__all__ = ["Services"]


@dataclass(frozen=True, slots=True)
class Services:
    server: ServerSettings
    """라우트가 설정에서 보는 것은 heymoa-server 연동값뿐입니다."""
    queue: AnalysisQueue
    approvals: ApprovalRegistry
    """**엔드포인트 둘이 같은 인스턴스를 봐야 합니다.** SSE가 `wait`하고 승인 API가
    `resolve`합니다. 요청마다 새로 만들면 승인이 영영 안 풀립니다."""
    send_chat_message: SendChatMessage
