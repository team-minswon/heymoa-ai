"""실시간 lane의 원장 변경을 관계가 보는 끝점 변화로 옮깁니다."""

from collections.abc import Sequence

from heymoa.application.dto.live.change import ChangeDto
from heymoa.application.dto.relations import EndpointChangeDto
from heymoa.domain.value_objects.relation_lifecycle import EndpointChange

__all__ = ["endpoint_changes"]


def endpoint_changes(changes: Sequence[ChangeDto]) -> tuple[EndpointChangeDto, ...]:
    """기존 명제를 바꾸는 변경만 끝점 변화로 냅니다. 명제를 새로 세우는 변경은 빠집니다.

    대상 명제의 종류와 적용 전 판을 같이 담습니다. 철회된 명제는 적용 뒤 스냅숏에 없기 때문입니다.
    """
    observed = []
    for change in changes:
        endpoint = EndpointChange.of_operation(change.operation)
        target = change.target
        if endpoint is not None and target is not None:
            observed.append(
                EndpointChangeDto(target.id.to_string(), endpoint, target.kind, target.revision)
            )
    return tuple(observed)
