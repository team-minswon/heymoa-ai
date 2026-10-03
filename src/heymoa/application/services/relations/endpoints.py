"""실시간 lane의 원장 변경을 관계가 보는 끝점 변화로 옮깁니다."""

from collections.abc import Sequence

from heymoa.application.dto.live.change import ChangeDto
from heymoa.application.services.relations.lifecycle import ObservedChange
from heymoa.domain.value_objects.relation_lifecycle import EndpointChange

__all__ = ["observe_changes"]


def observe_changes(changes: Sequence[ChangeDto]) -> tuple[ObservedChange, ...]:
    """기존 명제를 바꾸는 변경만 끝점 변화로 냅니다. 명제를 새로 세우는 변경은 빠집니다."""
    observed = []
    for change in changes:
        endpoint = EndpointChange.of_operation(change.operation)
        if endpoint is not None and change.target is not None:
            observed.append(ObservedChange(change.target.id.to_string(), endpoint))
    return tuple(observed)
