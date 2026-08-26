from collections.abc import Callable
from typing import Any

__all__ = ["Node"]

type Node = Callable[..., Any]
"""그래프 노드 하나.

LangGraph의 노드 타입은 `context_schema`가 붙으면 입력을 `Never`로 좁혀서, 정확한
서명을 그대로 넘길 수 없습니다. 실제 상태 타입은 각 노드 함수의 서명이 갖고, 이
별칭은 그것을 그래프에 넘길 때만 씁니다.
"""
