"""관계 사건 이력을 heymoa-server 원장에 읽고 씁니다. 이름만 옮기고 판정은 하지 않습니다.

관계 이력의 정본은 서버 원장 하나입니다([ADR](../../../../docs/decisions/2026-10-06-relation-ledger-on-server.md)).

읽은 이력은 회의별로 기억하고, 다음에는 마지막으로 받은 순번 뒤만 이어 받습니다. cycle 마다
전체를 받으면 회의 전체로 제곱에 비례합니다. 덧붙인 사건도 다음 읽기가 이어 받으므로 덧붙이기는
기억을 건드리지 않습니다.
"""

from collections import OrderedDict
from collections.abc import Mapping, Sequence

import httpx
from pydantic import BaseModel, ValidationError

from heymoa.application.dto.relations import RelationHistoryDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.relations import (
    RelationEventRepository,
    RelationLedgerAuthError,
    RelationLedgerError,
    RelationLedgerRejectedError,
)
from heymoa.application.policies.relations import RelationPolicy
from heymoa.domain.value_objects.language import Language
from heymoa.domain.value_objects.relation_lifecycle import (
    Actor,
    RelationEdgeVo,
    RelationEventType,
    RelationEventVo,
    RelationOriginVo,
)
from heymoa.infrastructure.server.live_mapping import to_wire_tsid
from heymoa.infrastructure.server.schemas.envelope import SuccessResponse
from heymoa.infrastructure.server.schemas.relations import (
    RelationAppendBody,
    RelationEndpointBody,
    RelationEventBody,
    RelationEventsRequest,
    RelationHistoryBody,
    RelationOriginBody,
    RelationStoredEventBody,
)

__all__ = ["HttpRelationLedger"]

_PAGE_LIMIT = 500
"""이력 한 쪽의 사건 수입니다. 전사 이어 읽기(`HttpLiveClient.load_segments`)와 같은 값입니다."""

_UNSTATED_REASON = "UNSTATED"
"""서버가 거절하면서 사유를 안 실었을 때 지표에 남기는 사유입니다."""

_RETRYABLE_CLIENT_ERRORS = frozenset({408, 429})
"""4xx 중 다시 하면 될 수 있는 응답입니다. 401 은 따로 올리고, 나머지 4xx(400 모양, 404 `NOTE_NOT_FOUND`)는
같은 요청을 다시 해도 같습니다."""

_ACCEPTED_TYPES = frozenset(
    {
        RelationEventType.ASSERTED,
        RelationEventType.INVALIDATED,
        RelationEventType.WITHDRAWN,
        RelationEventType.FLAGGED,
        RelationEventType.DIFF_FOR_REVIEW,
    }
)
"""원장이 받는 사건 종류입니다(APP-921 §9). 하나라도 다른 종류가 섞이면 묶음 전체가 400 입니다."""

_REMEMBERED_NOTES = 256
"""이력을 기억해 두는 회의 수입니다. 태스크 하나가 동시에 도는 회의보다 넉넉히 둡니다."""


class HttpRelationLedger(RelationEventRepository):
    def __init__(
        self, client: httpx.AsyncClient, policies: Mapping[Language, RelationPolicy]
    ) -> None:
        """Args:
        policies: 언어별 관계 정책입니다. 관계 종류마다 정의의 이름과 버전을 사건에 실어 보내는 데 씁니다.
        """
        self._client = client
        self._policies = policies
        self._histories: OrderedDict[Tsid, tuple[tuple[RelationEventVo, ...], int]] = OrderedDict()

    async def find_all_by_note_id(self, note_id: Tsid) -> tuple[RelationEventVo, ...]:
        return (await self.find_history_by_note_id(note_id)).events

    async def find_history_by_note_id(self, note_id: Tsid) -> RelationHistoryDto:
        """읽지 못하는 사건은 빼고 셉니다. 순번은 그 사건 뒤로 넘겨 다시 받지 않습니다."""
        # 읽다 실패하면 기억을 버려 다음에 처음부터 받습니다.
        known, since = self._histories.pop(note_id, ((), 0))
        received: list[RelationEventVo] = []
        dropped = 0
        page: int | None = since
        while page is not None:
            body = await self._read_page(note_id, page)
            if body.next_since is not None and body.next_since <= page:
                raise RelationLedgerError(f"다음 쪽 순번이 뒤로 갑니다: {page} → {body.next_since}")
            for item in body.events:
                event = _to_event(item)
                if event is None:
                    dropped += 1
                else:
                    received.append(event)
            since = body.events[-1].sequence if body.events else since
            page = body.next_since
        history = (*known, *received)
        self._histories[note_id] = (history, since)
        if len(self._histories) > _REMEMBERED_NOTES:
            self._histories.popitem(last=False)
        return RelationHistoryDto(history, dropped)

    async def save_all(
        self,
        note_id: Tsid,
        cycle_key: Tsid,
        events: Sequence[RelationEventVo],
        language: Language,
    ) -> tuple[str | None, ...]:
        if not events:
            return ()
        if unaccepted := {e.type for e in events} - _ACCEPTED_TYPES:
            raise RelationLedgerRejectedError(
                f"원장이 받지 않는 사건 종류입니다: {sorted(unaccepted)}"
            )
        path = _path(note_id)
        request = RelationEventsRequest(
            cycle_key=to_wire_tsid(cycle_key),
            events=tuple(self._to_body(e, self._policies[language]) for e in events),
        )
        try:
            response = await self._client.post(
                path,
                content=request.model_dump_json(),
                headers={"Content-Type": "application/json"},
            )
        except httpx.HTTPError as error:
            raise RelationLedgerError(f"{path}: {type(error).__name__}") from error
        results = _read(response, path, SuccessResponse[RelationAppendBody]).results
        if len(results) != len(events):
            raise RelationLedgerError(
                f"{path}: 사건 {len(events)}건에 결과가 {len(results)}건 왔습니다"
            )
        return tuple(
            None if item.status == "APPLIED" else item.reason or _UNSTATED_REASON
            for item in results
        )

    async def _read_page(self, note_id: Tsid, since: int) -> RelationHistoryBody:
        path = _path(note_id)
        try:
            response = await self._client.get(path, params={"since": since, "limit": _PAGE_LIMIT})
        except httpx.HTTPError as error:
            raise RelationLedgerError(f"{path}: {type(error).__name__}") from error
        return _read(response, path, SuccessResponse[RelationHistoryBody])

    def _to_body(self, event: RelationEventVo, policy: RelationPolicy) -> RelationEventBody:
        rule = policy.relations.get(event.edge.kind)
        if rule is None:
            raise RelationLedgerRejectedError(
                f"정책에 없는 관계라 보낼 수 없습니다: {event.edge.kind}"
            )
        origin = event.origin
        return RelationEventBody(
            type=event.type.value,
            actor=event.actor.value,
            source=_endpoint(event.edge.source, event.source_revision),
            target=_endpoint(event.edge.target, event.target_revision),
            kind=event.edge.kind,
            definition_version=rule.version,
            label=rule.label,
            reason=event.reason or None,
            origin=None
            if origin is None
            else RelationOriginBody(
                source=_endpoint(origin.edge.source, origin.source_revision),
                target=_endpoint(origin.edge.target, origin.target_revision),
                kind=origin.edge.kind,
            ),
        )


def _path(note_id: Tsid) -> str:
    return f"/internal/v1/notes/{to_wire_tsid(note_id)}/relation-events"


def _endpoint(proposal_id: str, revision: int) -> RelationEndpointBody:
    return RelationEndpointBody(proposal_id=proposal_id, revision=revision)


def _read[B: BaseModel](
    response: httpx.Response, path: str, envelope: type[SuccessResponse[B]]
) -> B:
    status = response.status_code
    if status == 401:
        raise RelationLedgerAuthError(f"{path}: server가 내부 토큰을 받지 않았습니다")
    if 400 <= status < 500 and status not in _RETRYABLE_CLIENT_ERRORS:
        raise RelationLedgerRejectedError(f"{path}: server가 {status}로 거절했습니다")
    if status != 200:
        raise RelationLedgerError(f"{path}: server가 {status}로 답했습니다")
    try:
        return envelope.model_validate_json(response.content).data
    except ValidationError as error:
        raise RelationLedgerError(f"{path}: 응답을 읽지 못했습니다") from error


def _to_event(body: RelationStoredEventBody) -> RelationEventVo | None:
    """원장 사건을 우리 사건으로 옮깁니다. 종류·행위자·판이 우리 규칙에 안 맞으면 `None` 입니다."""
    origin = body.origin
    try:
        return RelationEventVo(
            RelationEventType(body.type),
            RelationEdgeVo(body.source.proposal_id, body.target.proposal_id, body.kind),
            Actor(body.actor),
            body.source.revision,
            body.target.revision,
            body.reason or "",
            origin=None
            if origin is None
            else RelationOriginVo(
                RelationEdgeVo(origin.source.proposal_id, origin.target.proposal_id, origin.kind),
                origin.source.revision,
                origin.target.revision,
            ),
        )
    except ValueError:
        return None
