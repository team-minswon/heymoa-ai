"""실시간 lane 의 원장 변경을 관계가 보는 끝점 변화로 옮깁니다."""

import logging
from collections.abc import Mapping, Sequence

from heymoa.application.dto.json_value import JsonValue
from heymoa.application.dto.live.change import ChangeDto
from heymoa.application.dto.relations import EndpointChangeDto
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.relations.lifecycle import EndpointChange

__all__ = [
    "SAVED_RECORD",
    "endpoint_changes",
    "from_pending_record",
    "to_pending_record",
]

_PENDING = "pendingEndpoints"

SAVED_RECORD: Mapping[str, JsonValue] = {"endpointsSaved": True}
"""끝점 변화를 이미 쌓은 열린 시도의 문서입니다. 시도를 닫을 때 주기 기록으로 덮입니다."""

logger = logging.getLogger(__name__)


def endpoint_changes(changes: Sequence[ChangeDto]) -> tuple[EndpointChangeDto, ...]:
    """기존 명제를 바꾸는 변경만 끝점 변화로 냅니다. 대상 명제의 종류와 적용 전 판을 같이 담습니다."""
    observed = []
    for change in changes:
        endpoint = EndpointChange.of_operation(change.operation)
        target = change.target
        if endpoint is not None and target is not None:
            observed.append(
                EndpointChangeDto(target.id.to_string(), endpoint, target.kind, target.revision)
            )
    return tuple(observed)


def to_pending_record(endpoints: Sequence[EndpointChangeDto]) -> dict[str, JsonValue]:
    """apply 전에 열린 시도에 적어 둘 끝점 변화 문서를 만듭니다."""
    items: list[JsonValue] = [
        {
            "proposition": item.proposition,
            "change": item.change.value,
            "kind": item.kind.value,
            "revision": item.revision,
        }
        for item in endpoints
    ]
    return {_PENDING: items}


def from_pending_record(record: Mapping[str, JsonValue] | None) -> tuple[EndpointChangeDto, ...]:
    """열린 시도에 적어 둔 끝점 변화를 되읽습니다. 모양이 틀린 항목은 로그만 남기고 건너뜁니다."""
    items = (record or {}).get(_PENDING)
    if not isinstance(items, list):
        return ()
    parsed = []
    for item in items:
        try:
            parsed.append(_from_item(item))
        except ValueError:
            logger.warning("적어 둔 끝점 변화를 읽지 못해 건너뜁니다: item=%r", item)
    return tuple(parsed)


def _from_item(item: JsonValue) -> EndpointChangeDto:
    if not isinstance(item, dict):
        raise ValueError(item)
    proposition, change, kind, revision = (
        item.get(key) for key in ("proposition", "change", "kind", "revision")
    )
    if not (
        isinstance(proposition, str)
        and isinstance(change, str)
        and isinstance(kind, str)
        and isinstance(revision, int)
    ):
        raise ValueError(item)
    return EndpointChangeDto(proposition, EndpointChange(change), ProposalKind(kind), revision)
