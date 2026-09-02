"""오케스트레이터가 고를 수 있는 한 갈래.

갈래가 이름과 그래프와 "이 호출이 내 것인가"를 스스로 들고 옵니다. 그래서 갈래를
늘릴 때 라우터를 안 고칩니다.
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
    """노드로 끼울 것입니다. **컴파일된 서브그래프를 그대로 넣으세요.**

    함수로 감싸 부르면 승인에서 재개할 때 감싼 노드가 통째로 다시 돕니다.
    """

    claims_call: Callable[[ToolCall], bool]
    """이 호출을 내가 맡나. 인자가 틀렸으면 맡지 않습니다.

    아무도 안 맡은 호출은 거절 갈래가 받아서 한 자리에서 답합니다.
    """
