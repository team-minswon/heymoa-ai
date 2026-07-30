"""어느 노드의 출력이 사용자에게 무엇으로 보이나. 이름은 조립하는 쪽이 채웁니다."""

from dataclasses import dataclass, field

__all__ = ["NodeRoles"]


@dataclass(frozen=True, slots=True)
class NodeRoles:
    answers: frozenset[str] = frozenset()
    """텍스트를 바로 흘리는 노드입니다. 최종 답을 쓰는 자리입니다."""

    narrates: frozenset[str] = frozenset()
    """도구를 부르기 전 계획을 쓰는 노드입니다. 모아 두고 호출이 확정될 때 흘립니다."""

    runs_tools: frozenset[str] = field(default_factory=frozenset)
    """`ToolMessage`를 내는 노드입니다. 여기 없는 노드의 것은 무시합니다.

    **목록이 비면 지난 턴의 도구 사건이 이번 턴에 다시 나갑니다.** 부모가 받는
    업데이트에 서브그래프의 상태 전체가 실려서입니다.
    """
