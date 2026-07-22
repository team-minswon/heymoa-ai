"""LangGraph runtime context.

**여기 담긴 것은 checkpoint에 안 남습니다.** `configurable`에 넣으면
`get_checkpoint_metadata`가 스칼라를 전부 metadata로 복사해서 크리덴셜이 DB에 남습니다.

`graph.py`가 아니라 별도 모듈인 이유는 도구들이 이걸 가리키는데, 도구를 `graph.py`가
레지스트리로 물어서 한 파일에 두면 import가 순환하기 때문입니다.
"""

from dataclasses import dataclass

from heymoa_ai.domain.entities.chat import ChatTurn

__all__ = ["ChatContext"]


@dataclass(frozen=True, slots=True)
class ChatContext:
    """실행마다 새로 만들어집니다. 도구는 `runtime.context.turn`으로 워크스페이스를 읽습니다 —
    **모델이 정할 수 없는 값이라는 것이 요점입니다.**"""

    turn: ChatTurn
    excludes_current_note: bool = False
    """`meeting` profile이 검색에서 현재 노트를 빼는 스위치입니다.

    도구 인자가 아니라 여기 있는 이유는 **모델이 뒤집을 수 없어야** 하기 때문입니다.
    """
