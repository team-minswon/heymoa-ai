import pytest

from heymoa.domain.value_objects.relations.lifecycle import (
    Actor,
    RelationEdgeVo,
    RelationEventType,
    RelationEventVo,
    RelationHistoryError,
    RelationOriginVo,
    RelationStatus,
    fold_relation_events,
    split_foldable_events,
)

_EDGE = RelationEdgeVo("action", "decision", "IMPLEMENTS")


def _event(type_: RelationEventType, *, keep: bool = True) -> RelationEventVo:
    actor = Actor.USER if type_.is_human_decision() else Actor.AI
    return RelationEventVo(type_, _EDGE, actor, 1, 1, keep=keep)


def _fold(*types: RelationEventType) -> RelationStatus:
    return fold_relation_events([_event(type_) for type_ in types])[_EDGE].status


def test_제안하면_제안_상태입니다() -> None:
    assert _fold(RelationEventType.ASSERTED) is RelationStatus.PROPOSED


def test_재확인_표시는_상태를_바꾸지_않고_표시만_켭니다() -> None:
    state = fold_relation_events(
        [_event(RelationEventType.ASSERTED), _event(RelationEventType.FLAGGED)]
    )
    assert (state[_EDGE].status, state[_EDGE].needs_recheck) == (RelationStatus.PROPOSED, True)


def test_재판정이_유지하면_재확인_표시가_꺼집니다() -> None:
    events = [
        _event(RelationEventType.ASSERTED),
        _event(RelationEventType.FLAGGED),
        _event(RelationEventType.REJUDGED),
    ]
    assert fold_relation_events(events)[_EDGE].needs_recheck is False


def test_재판정이_버리면_무효입니다() -> None:
    events = [_event(RelationEventType.ASSERTED), _event(RelationEventType.REJUDGED, keep=False)]
    assert fold_relation_events(events)[_EDGE].status is RelationStatus.INVALID


def test_제안_전_사건은_이력_위반입니다() -> None:
    with pytest.raises(RelationHistoryError):
        _fold(RelationEventType.FLAGGED)


def test_사람이_기각한_관계를_AI_철회가_바꾸면_이력_위반입니다() -> None:
    with pytest.raises(RelationHistoryError):
        _fold(RelationEventType.ASSERTED, RelationEventType.REJECTED, RelationEventType.WITHDRAWN)


def test_사람이_승인한_관계를_AI_재판정이_바꾸면_이력_위반입니다() -> None:
    with pytest.raises(RelationHistoryError):
        _fold(RelationEventType.ASSERTED, RelationEventType.APPROVED, RelationEventType.REJUDGED)


def test_사람이_승인한_관계도_끝점이_사라지면_무효가_됩니다() -> None:
    assert (
        _fold(RelationEventType.ASSERTED, RelationEventType.APPROVED, RelationEventType.INVALIDATED)
        is RelationStatus.INVALID
    )


def test_차이_기록은_사람_판단을_바꾸지_않습니다() -> None:
    assert (
        _fold(
            RelationEventType.ASSERTED,
            RelationEventType.APPROVED,
            RelationEventType.DIFF_FOR_REVIEW,
        )
        is RelationStatus.APPROVED
    )


def test_열린_관계를_다시_제안하면_이력_위반입니다() -> None:
    with pytest.raises(RelationHistoryError):
        _fold(RelationEventType.ASSERTED, RelationEventType.ASSERTED)


def test_무효가_된_관계는_새_제안으로_다시_열립니다() -> None:
    assert (
        _fold(RelationEventType.ASSERTED, RelationEventType.INVALIDATED, RelationEventType.ASSERTED)
        is RelationStatus.PROPOSED
    )


def test_자기_자신과의_관계는_만들_수_없습니다() -> None:
    with pytest.raises(ValueError, match="자기 자신"):
        RelationEdgeVo("same", "same", "SUPPORTS")


def test_승인을_AI가_내면_만들_수_없습니다() -> None:
    with pytest.raises(ValueError, match="사람만"):
        RelationEventVo(RelationEventType.APPROVED, _EDGE, Actor.AI, 1, 1)


def test_무효가_된_관계는_사람이_판단할_수_없습니다() -> None:
    with pytest.raises(RelationHistoryError):
        _fold(RelationEventType.ASSERTED, RelationEventType.INVALIDATED, RelationEventType.APPROVED)


def test_사람은_철회된_관계를_다시_승인할_수_있습니다() -> None:
    assert (
        _fold(RelationEventType.ASSERTED, RelationEventType.WITHDRAWN, RelationEventType.APPROVED)
        is RelationStatus.APPROVED
    )


def test_옮겨_온_관계의_원래_판은_1_이상입니다() -> None:
    with pytest.raises(ValueError, match="판"):
        RelationOriginVo(RelationEdgeVo("a", "b", "SUPPORTS"), 0, 1)


def test_접을_수_없는_사건은_빼고_나머지로_접습니다() -> None:
    """서버 원장의 이력이 규칙을 어겨도 읽기가 영영 막히지 않게 합니다."""
    asserted = RelationEventVo(RelationEventType.ASSERTED, _EDGE, Actor.AI, 1, 1)
    again = RelationEventVo(RelationEventType.ASSERTED, _EDGE, Actor.AI, 1, 1, "다시")
    kept, dropped = split_foldable_events([asserted, again])
    assert (kept, dropped) == ((asserted,), (again,))


def test_제안_전에_온_사건은_뺍니다() -> None:
    flagged = RelationEventVo(RelationEventType.FLAGGED, _EDGE, Actor.AI, 1, 1)
    assert split_foldable_events([flagged]) == ((), (flagged,))
