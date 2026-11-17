from enum import StrEnum

__all__ = ["TraversalDirection", "TraversalOutcome"]


class TraversalDirection(StrEnum):
    OUTGOING = "OUTGOING"
    INCOMING = "INCOMING"
    BOTH = "BOTH"

    def accepts_endpoints(self, *, source_in_frontier: bool, target_in_frontier: bool) -> bool:
        """frontier 에서 이 방향으로 볼 때 그 관계가 직접 관계인지 판정합니다."""
        if self is TraversalDirection.OUTGOING:
            return source_in_frontier
        if self is TraversalDirection.INCOMING:
            return target_in_frontier
        return source_in_frontier or target_in_frontier


class TraversalOutcome(StrEnum):
    """탐색이 멈춘 이유입니다. 어느 상한에 잘렸는지까지 가립니다."""

    NO_RELATIONS = "NO_RELATIONS"
    COMPLETE = "COMPLETE"
    DEPTH_LIMIT = "DEPTH_LIMIT"
    ITEM_LIMIT = "ITEM_LIMIT"
    RELATION_LIMIT = "RELATION_LIMIT"
    READ_LIMIT = "READ_LIMIT"
    TIME_LIMIT = "TIME_LIMIT"

    @property
    def is_partial(self) -> bool:
        """상한에 잘려 읽지 못한 frontier 가 남았는지 판정합니다."""
        return self not in (TraversalOutcome.NO_RELATIONS, TraversalOutcome.COMPLETE)
