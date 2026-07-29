"""LangGraph runtime context.

**여기 담긴 것은 checkpoint에 안 남습니다.** 크리덴셜이 이 길로만 흐르는 이유는
CLAUDE.md 규칙 3에 있습니다.

`graph.py`에 합치면 **import가 순환합니다** — `graph.py` → registry → provider → 도구가
다시 `ChatContext`를 가리킵니다. 그래서 별도 모듈입니다.
"""

from dataclasses import dataclass

from heymoa_ai.chat.domain.entities import ChatTurn

__all__ = ["ChatContext"]


@dataclass(frozen=True, slots=True)
class ChatContext:
    """실행마다 새로 만듭니다. **여기 있는 값은 모델이 정할 수 없다는 것이 요점입니다.**"""

    turn: ChatTurn
    excludes_current_note: bool = False
    """`meeting` profile이 검색에서 현재 노트를 뺍니다. 도구 인자였다면 모델이 뒤집습니다."""
