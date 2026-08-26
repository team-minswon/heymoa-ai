"""어느 노드의 출력이 사용자에게 무엇으로 보이나. 이름은 조립하는 쪽이 채웁니다."""

from dataclasses import dataclass

__all__ = ["NodeRoles"]


@dataclass(frozen=True, slots=True)
class NodeRoles:
    answers: frozenset[str] = frozenset()
    """텍스트를 바로 흘리는 노드입니다. 최종 답을 쓰는 자리입니다."""

    narrates: frozenset[str] = frozenset()
    """도구를 부르기 전 계획을 쓰는 노드입니다. 모아 두고 호출이 확정될 때 흘립니다."""
