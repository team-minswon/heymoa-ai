"""라우트가 앱에서 꺼내 쓰는 것.

여기에 적은 것이 웹 표면이 필요한 전부입니다. 조립 결과를 그대로 받으면 조립이 바뀔 때
라우트가 따라 바뀝니다. 채우는 것은 `heymoa/main.py`입니다.
"""

from collections.abc import Callable
from dataclasses import dataclass, field

from heymoa.application.policies.callback import TrustedOrigins
from heymoa.application.services.background_runs import BackgroundRuns
from heymoa.application.services.chat_message import ChatMessageService
from heymoa.application.services.project_execution import ProjectExecution
from heymoa.application.services.turn_runs import TurnRuns

__all__ = ["Services"]


@dataclass(frozen=True, slots=True)
class Services:
    """앱 수명 동안 하나입니다. 자원(연결 풀·클라이언트)은 안 담습니다."""

    project_analysis: ProjectExecution
    chat: ChatMessageService
    """엔드포인트 둘이 같은 인스턴스를 봐야 합니다. 승인 재개도 같은 유스케이스입니다."""

    callback_origins: TrustedOrigins
    """어느 주소로 알려도 되는지입니다. 라우트가 접수 단계에서 이것으로 거릅니다."""

    turns: TurnRuns
    """턴을 백그라운드로 돌리는 자리입니다. 종료 때 lifespan 이 여기를 기다립니다."""

    analyses: BackgroundRuns = field(default_factory=BackgroundRuns)
    """응답 뒤에 도는 프로젝트 분석입니다. 종료 때 lifespan 이 턴과 함께 기다립니다."""

    stop_intake: Callable[[], None] = lambda: None
    """큐에서 새 일을 더 받지 않게 합니다. 종료 때 턴을 기다리기 전에 부릅니다."""
