"""라우트가 앱에서 꺼내 쓰는 것.

여기에 적은 것이 웹 표면이 필요한 전부입니다. 조립 결과를 그대로 받으면 조립이 바뀔 때
라우트가 따라 바뀝니다. 채우는 것은 `heymoa/main.py`입니다.
"""

from collections.abc import Callable
from dataclasses import dataclass

from heymoa.application.services.chat.chat_message_service import ChatMessageService
from heymoa.application.services.chat.title import ChatTitleService
from heymoa.application.services.chat.turn_run_service import TurnRunService
from heymoa.application.services.internal_search_service import InternalSearchService
from heymoa.application.services.prompt_version_service import PromptVersionService
from heymoa.presentation.internal_auth import InternalAuth

__all__ = ["Services"]


@dataclass(frozen=True, slots=True)
class Services:
    """앱 수명 동안 하나입니다. 자원(연결 풀·클라이언트)은 안 담습니다."""

    chat: ChatMessageService
    """엔드포인트 둘이 같은 인스턴스를 봐야 합니다. 승인 재개도 같은 유스케이스입니다."""

    turns: TurnRunService
    """턴을 백그라운드로 돌리는 자리입니다. 종료 때 lifespan 이 여기를 기다립니다."""

    prompts: PromptVersionService

    titles: ChatTitleService
    """첫 질문·답으로 채팅 제목을 짓습니다(APP-1430)."""
    internal_search: InternalSearchService
    """server 가 외부 에이전트 대신 부르는 검색입니다."""

    auth: InternalAuth = InternalAuth()
    """내부 경로 호출자 확인입니다. 기본값은 기존 경로를 막지 않고, 항상 막는 경로는 전부 거절합니다."""

    stop_intake: Callable[[], None] = lambda: None
    """큐에서 새 일을 더 받지 않게 합니다. 종료 때 턴을 기다리기 전에 부릅니다."""
