"""라우트가 앱에서 꺼내 쓰는 서비스입니다."""

from dataclasses import dataclass

from heymoa.application.services.chat.chat_message_service import ChatMessageService
from heymoa.application.services.chat.title import ChatTitleService
from heymoa.application.services.chat.turn_run_service import TurnRunService
from heymoa.application.services.internal_search_service import InternalSearchService
from heymoa.application.services.prompt_version_service import PromptVersionService
from heymoa.presentation.internal_auth import InternalAuth

__all__ = ["AppState"]


@dataclass(frozen=True, slots=True)
class AppState:
    """라우트가 쓰는 서비스 묶음입니다. 앱 수명 동안 하나입니다."""

    chat: ChatMessageService
    """채팅 턴과 승인 재개를 처리합니다."""

    turns: TurnRunService
    """턴을 백그라운드로 돌립니다."""

    prompts: PromptVersionService

    titles: ChatTitleService
    """첫 질문·답으로 채팅 제목을 짓습니다."""

    internal_search: InternalSearchService
    """server 가 외부 에이전트 대신 부르는 검색입니다."""

    auth: InternalAuth
    """내부 경로 호출자 확인입니다."""
