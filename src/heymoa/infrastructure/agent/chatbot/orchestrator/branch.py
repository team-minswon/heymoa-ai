"""오케스트레이터가 고를 수 있는 한 갈래입니다."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

__all__ = ["Branch", "ToolCall"]

type ToolCall = Mapping[str, Any]
"""모델이 만든 호출입니다. 검증 전이라 `args` 가 dict 가 아닐 수도 있습니다."""


@dataclass(frozen=True, slots=True)
class Branch:
    name: str
    """그래프의 노드 이름입니다. 라우터가 돌려주는 값입니다."""

    graph: Any
    """노드로 끼울 컴파일된 서브그래프입니다."""

    claims_call: Callable[[ToolCall], bool]
    """이 호출을 이 갈래가 맡는지 봅니다. 인자가 틀렸으면 맡지 않습니다."""

    answers_leftovers: bool = False
    """참이면 자기가 맡은 호출이 섞인 메시지를 통째로 받아, 남은 호출에는 실행하지 않고 답합니다."""

    fan_out: Callable[[ToolCall], Mapping[str, Any]] | None = None
    """있으면 호출마다 따로 보냅니다. 받은 호출 하나로 이 갈래의 입력을 만듭니다."""
