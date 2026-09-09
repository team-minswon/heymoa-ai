import pytest

from heymoa.domain.value_objects.knowledge_graph import TraversalDirection, TraversalOutcome


def test_상한에_잘린_사유만_부분_결과입니다() -> None:
    assert {outcome for outcome in TraversalOutcome if outcome.is_partial} == {
        TraversalOutcome.DEPTH_LIMIT,
        TraversalOutcome.ITEM_LIMIT,
        TraversalOutcome.RELATION_LIMIT,
        TraversalOutcome.READ_LIMIT,
        TraversalOutcome.TIME_LIMIT,
    }


@pytest.mark.parametrize(
    ("direction", "accepted"),
    [
        (TraversalDirection.OUTGOING, (True, False)),
        (TraversalDirection.INCOMING, (False, True)),
        (TraversalDirection.BOTH, (True, True)),
    ],
)
def test_방향은_frontier_가_관계의_어느_끝에_있는지로_정합니다(
    direction: TraversalDirection, accepted: tuple[bool, bool]
) -> None:
    """(frontier 가 source 일 때, frontier 가 target 일 때) 직접 관계로 치는가입니다."""
    assert (
        direction.accepts_endpoints(source_in_frontier=True, target_in_frontier=False),
        direction.accepts_endpoints(source_in_frontier=False, target_in_frontier=True),
    ) == accepted
