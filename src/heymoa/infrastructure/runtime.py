"""턴 하나의 실행 맥락. 여기 담긴 것은 checkpoint에 남지 않습니다.

크리덴셜이 이 길로만 흐릅니다. state는 물론 configurable에 문자열로 넣어도
checkpoint metadata에 영속화됩니다.

**`agent/`가 아니라 여기 있는 이유**는 그래프도 도구도 이것을 읽기 때문입니다.
`agent/`에 두면 도구가 그래프를 물게 되고 두 트리가 서로를 import합니다.
"""

from dataclasses import dataclass

from heymoa.application.dto.credentials import ToolCredentials
from heymoa.application.interfaces.context import ContextSource
from heymoa.domain.entities.chat import ChatTurn
from heymoa.infrastructure.observability import TurnMetrics

__all__ = ["AgentContext"]


@dataclass(frozen=True, slots=True)
class AgentContext:
    """턴마다 새로 만듭니다. 여기 있는 값은 모델이 정할 수 없습니다."""

    turn: ChatTurn
    credentials: ToolCredentials
    sources: ContextSource
    """이 턴 동안 쓰는 조회 창구입니다. 턴이 끝나면 같이 버려집니다."""

    metrics: TurnMetrics
    """이 턴의 계측입니다. **노드가 지표를 받는 길이 이것뿐입니다** — 그래프는 기동 때
    한 번 컴파일되니 클로저에 담으면 턴끼리 섞입니다.

    `frozen`인데 담을 수 있는 이유는 이 객체를 바꾸지 않고 그 안에 쌓기 때문입니다.
    """

    exclude_note_id: str | None = None
    """검색에서 뺄 노트입니다. 컨텍스트가 이미 통째로 들고 있는 노트를 다시 찾으면
    근거가 두 벌이 됩니다. 도구 인자로 두면 모델이 뒤집을 수 있어 여기 있습니다."""

    def token(self, provider: str) -> str:
        """그 연동의 단기 토큰입니다. 없으면 빈 문자열입니다.

        도구가 `credentials.values`를 직접 뒤지지 않게 합니다. 뒤지면 도구마다
        기본값 처리가 갈리고, 하나가 `None`을 헤더에 실어 401로 끝납니다.
        """
        return self.credentials.values.get(provider, "")
