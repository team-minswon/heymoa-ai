from collections.abc import Callable
from typing import Any

__all__ = ["Node"]

type Node = Callable[..., Any]
"""그래프 노드 하나의 타입입니다."""
