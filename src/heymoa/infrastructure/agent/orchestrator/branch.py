"""오케스트레이터가 고를 수 있는 한 갈래.

**갈래가 자기를 설명합니다.** 이름과 그래프와 "이 호출이 내 것인가"를 스스로 들고
옵니다. 오케스트레이터는 목록만 받고 무슨 갈래가 있는지 모릅니다.

갈래를 늘릴 때 라우터를 안 고치는 것이 이 타입의 전부입니다. 예전에는 라우팅이
`if` 사슬이어서 갈래를 하나 늘리면 조립과 라우팅을 같이 열어야 했습니다.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

__all__ = ["Branch", "ToolCall"]

type ToolCall = Mapping[str, Any]
"""모델이 만든 호출입니다. **검증 전**이라 `args`가 dict가 아닐 수도 있습니다."""


@dataclass(frozen=True, slots=True)
class Branch:
    name: str
    """그래프의 노드 이름입니다. 라우터가 돌려주는 값이 이것입니다."""

    graph: Any
    """노드로 끼울 것입니다. 컴파일된 서브그래프거나 함수입니다.

    서브그래프를 함수로 감싸 부르면 승인에서 재개할 때 감싼 노드가 통째로 다시
    돕니다. 컴파일된 것을 그대로 넣으세요.
    """

    claims: Callable[[ToolCall], bool]
    """이 호출을 내가 맡나. **인자가 틀렸으면 맡지 않습니다.**

    맡아 놓고 안에서 실패하면 실패 문구가 갈래마다 갈립니다. 아무도 안 맡은 호출은
    거절 갈래가 받아서 한 자리에서 답합니다.
    """
