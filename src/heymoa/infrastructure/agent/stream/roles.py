"""어느 노드의 출력이 사용자에게 무엇으로 보이나.

`events`가 노드 이름을 알면 갈래를 늘릴 때 공통 모듈을 고쳐야 합니다. 그래서
이름을 조립 루트가 채워서 넘깁니다.
"""

from dataclasses import dataclass, field

__all__ = ["NodeRoles"]


@dataclass(frozen=True, slots=True)
class NodeRoles:
    answers: frozenset[str] = frozenset()
    """텍스트를 바로 흘리는 노드입니다. 최종 답을 쓰는 자리입니다."""

    narrates: frozenset[str] = frozenset()
    """도구를 부르기 전 계획을 쓰는 노드입니다. 모아 두고 도구 호출이 확정될 때 흘립니다.

    모아 두는 이유는, 도구를 안 부르고 끝난 텍스트는 상위가 다시 쓰기 때문입니다.
    그대로 흘리면 같은 말이 두 번 나갑니다.
    """

    runs_tools: frozenset[str] = field(default_factory=frozenset)
    """`ToolMessage`를 내는 노드입니다. 여기 없는 노드의 `ToolMessage`는 무시합니다.

    서브그래프를 노드로 끼우면 부모가 받는 업데이트에 그 서브그래프의 **상태 전체**가
    실립니다. 누적된 이력이 통째로 들어 있어서, 화이트리스트가 없으면 지난 턴의
    도구 사건이 이번 턴에 다시 나갑니다.
    """
