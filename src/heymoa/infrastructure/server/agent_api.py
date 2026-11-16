"""에이전트 내부 경로(`/internal/v1/**` 의 에이전트 읽기·쓰기)를 부르는 어댑터입니다.

읽기는 쿼리 `requestedBy`·`turnId`, 쓰기는 `approvalId`·`requestedBy` 를 싣습니다. 응답 봉투를 풀고,
실패는 상태와 오류 코드로 `AgentApiError` 에 옮기기만 합니다. 무엇을 읽고 쓸지는 도구가 정합니다.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from string import Formatter
from typing import Any
from urllib.parse import quote

import httpx

from heymoa.application.identifiers.tsid import CANONICAL_TSID
from heymoa.application.policies.runtime import ServerReadRetryPolicy
from heymoa.domain.entities.chat import ChatTurn
from heymoa.infrastructure.server import INTERNAL_TOKEN_HEADER
from heymoa.infrastructure.server.read_retry import get_with_retry

__all__ = ["AgentApi", "AgentApiError", "AgentApiFailure", "WriteOutcome"]

_TSID = re.compile(CANONICAL_TSID)
"""server id 의 모양입니다(계약의 13자리 TSID pattern)."""
_LABEL = re.compile(r"^[A-Z0-9]{1,8}$")
"""정규화된 화자 라벨의 모양입니다(계약 `AssignSpeakersRequest.label`)."""
_WORKSPACE = "workspace_id"
"""워크스페이스는 늘 턴(대화)의 것입니다. 모델 인자에서 받지 않습니다."""


class AgentApiFailure(StrEnum):
    UNAVAILABLE = "unavailable"
    """server 가 답하지 않았습니다(연결·시간 초과·5xx)."""
    SCOPE_DENIED = "scope_denied"
    """대상이 대화의 워크스페이스나 카드 범위 밖입니다."""
    APPROVAL_INVALID = "approval_invalid"
    """승인 행이 없거나, 같은 승인으로 다른 요청을 보냈습니다."""
    MAIL_LIMIT = "mail_limit"
    """요청자의 오늘 회의 결과 메일 한도에 닿았습니다."""
    NOT_FOUND = "not_found"
    TURN_GONE = "turn_gone"
    """이 대화 턴이 server 에 없습니다(끝났거나 다른 사람의 턴). 대상이 없는 것과 다릅니다."""
    INVALID_REQUEST = "invalid_request"
    """요청 모양이 틀렸습니다(400). 일괄 상한 초과도 여기입니다."""
    REFUSED = "refused"
    """상태 규칙이 막았습니다(확정된 검토, 끝나지 않은 회의 같은 것)."""
    INVALID_RESPONSE = "invalid_response"


_BY_CODE = {
    "AGENT_SCOPE_DENIED": AgentApiFailure.SCOPE_DENIED,
    "AGENT_APPROVAL_INVALID": AgentApiFailure.APPROVAL_INVALID,
    "NOTE_RESULT_MAIL_RATE_LIMITED": AgentApiFailure.MAIL_LIMIT,
    "AGENT_CHAT_TURN_NOT_FOUND": AgentApiFailure.TURN_GONE,
    # 멤버가 아닌 요청자에게 server 는 워크스페이스가 없다고 답합니다(존재를 숨김).
    "WORKSPACE_NOT_FOUND": AgentApiFailure.SCOPE_DENIED,
}


class AgentApiError(Exception):
    def __init__(self, failure: AgentApiFailure, detail: str = "") -> None:
        super().__init__(failure.value)
        self.failure = failure
        self.detail = detail
        """server 가 준 오류 코드와 문구입니다. 모델에게 자료로만 실립니다."""


@dataclass(frozen=True, slots=True)
class WriteOutcome:
    data: Any
    """쓰기 뒤 대상의 모습입니다."""
    target_kind: str
    target_id: str
    overwritten: tuple[str, ...] = ()
    """승인 뒤 사람이 바꾼 것을 덮어쓴 필드입니다."""
    items: tuple[Mapping[str, Any], ...] = ()
    """일괄 쓰기의 항목별 결과(`status`·`body`)입니다. 일부가 거절돼도 나머지는 반영됩니다."""


class AgentApi:
    def __init__(
        self, client: httpx.AsyncClient, token: str, retry: ServerReadRetryPolicy | None
    ) -> None:
        self._client = client
        self._token = token
        self._retry = retry

    async def read(
        self,
        template: str,
        turn: ChatTurn,
        ids: Mapping[str, Any] | None = None,
        **params: str | int | bool | list[str],
    ) -> Any:
        """에이전트 읽기 경로 하나를 읽어 봉투의 `data` 를 돌려줍니다. 경로 자리는 `_path` 가 채웁니다."""
        path = _path(template, turn, ids or {})
        query = {"requestedBy": turn.requested_by_user_id, "turnId": turn.turn_id, **params}
        try:
            response = await get_with_retry(
                self._client,
                path,
                self._retry,
                params=_wire(query),
                headers={INTERNAL_TOKEN_HEADER: self._token},
                follow_redirects=False,
            )
        except httpx.RequestError as error:
            raise AgentApiError(AgentApiFailure.UNAVAILABLE) from error
        return _data(response)

    async def write(
        self,
        method: str,
        template: str,
        turn: ChatTurn,
        ids: Mapping[str, Any],
        approval_id: str,
        body: Mapping[str, Any] | None,
    ) -> WriteOutcome:
        """승인된 쓰기 하나를 보냅니다. 다시 보내지 않습니다 — 같은 승인의 재시도는 재개가 맡습니다."""
        path = _path(template, turn, ids)
        query = {"approvalId": approval_id, "requestedBy": turn.requested_by_user_id}
        try:
            response = await self._client.request(
                method,
                path,
                params=query,
                json=body,
                headers={INTERNAL_TOKEN_HEADER: self._token},
                follow_redirects=False,
            )
        except httpx.RequestError as error:
            raise AgentApiError(AgentApiFailure.UNAVAILABLE) from error
        return _outcome(_data(response))


def _path(template: str, turn: ChatTurn, ids: Mapping[str, Any]) -> str:
    """경로 자리를 채웁니다. **모델이 준 id 가 경로에 실리는 곳은 여기 하나입니다.**

    자리마다 계약의 모양(TSID, 화자 라벨)을 검사하고 퍼센트 인코딩합니다. 모양이 틀리면 보내지 않습니다 —
    `../`·`?`·`/` 가 섞인 id 로 다른 내부 경로를 부르는 길을 막습니다. 워크스페이스는 턴에서만 채웁니다.

    Raises:
        AgentApiError: 모양이 틀린 id 가 있거나 자리가 비었습니다(`INVALID_REQUEST`).
    """
    values: dict[str, str] = {}
    for _, field, _, _ in Formatter().parse(template):
        if not field:
            continue
        if field == _WORKSPACE:
            # server 가 턴 요청에 실어 준 값입니다. 모양은 그쪽이 정하고 여기서는 인코딩만 합니다.
            values[field] = quote(turn.workspace_id, safe="")
            continue
        value = ids.get(field)
        pattern = _LABEL if field == "label" else _TSID
        if not isinstance(value, str) or not pattern.match(value):
            raise AgentApiError(
                AgentApiFailure.INVALID_REQUEST, f"경로 자리 {field} 의 모양이 틀렸습니다"
            )
        values[field] = quote(value, safe="")
    return template.format(**values)


def _wire(query: Mapping[str, str | int | bool | list[str]]) -> dict[str, str | int | list[str]]:
    return {
        key: str(value).lower() if isinstance(value, bool) else value
        for key, value in query.items()
        if value != ""
    }


def _data(response: httpx.Response) -> Any:
    if response.status_code >= 500:
        raise AgentApiError(AgentApiFailure.UNAVAILABLE, f"HTTP {response.status_code}")
    try:
        payload = response.json()
    except ValueError as error:
        raise AgentApiError(AgentApiFailure.INVALID_RESPONSE) from error
    if not isinstance(payload, dict):
        raise AgentApiError(AgentApiFailure.INVALID_RESPONSE)
    if response.status_code >= 400 or payload.get("success") is not True:
        raise _failure(response.status_code, payload.get("error"))
    return payload.get("data")


def _failure(status: int, error: object) -> AgentApiError:
    code = str(error.get("code") or "") if isinstance(error, Mapping) else ""
    message = str(error.get("message") or "") if isinstance(error, Mapping) else ""
    detail = " ".join(part for part in (code, message) if part)
    if code in _BY_CODE:
        return AgentApiError(_BY_CODE[code], detail)
    if status == 404:
        return AgentApiError(AgentApiFailure.NOT_FOUND, detail)
    if status == 400:
        return AgentApiError(AgentApiFailure.INVALID_REQUEST, detail)
    if status in (401, 403):
        return AgentApiError(AgentApiFailure.SCOPE_DENIED, detail)
    if status in (409, 422):
        return AgentApiError(AgentApiFailure.REFUSED, detail)
    return AgentApiError(AgentApiFailure.INVALID_RESPONSE, detail)


def _outcome(data: Any) -> WriteOutcome:
    """쓰기 응답(`data`·`target`·`overwritten`)이나 일괄 응답(`items`)을 읽습니다."""
    if not isinstance(data, Mapping):
        raise AgentApiError(AgentApiFailure.INVALID_RESPONSE)
    items = tuple(_item(each) for each in data.get("items") or () if isinstance(each, Mapping))
    target = data.get("target")
    if not isinstance(target, Mapping):
        if not items:
            raise AgentApiError(AgentApiFailure.INVALID_RESPONSE)
        target = {}
    return WriteOutcome(
        data=data.get("data"),
        target_kind=str(target.get("kind") or ""),
        target_id=str(target.get("id") or ""),
        overwritten=_fields(data.get("overwritten"), *(each["overwritten"] for each in items)),
        items=items,
    )


def _item(item: Mapping[str, Any]) -> dict[str, Any]:
    """일괄 응답의 항목 하나를 `status`·`body`·`overwritten` 으로 맞춥니다. server 의 일괄 응답은 두 꼴입니다.

    - 항목마다 따로 반영(할 일 일괄): `{status, body}`. 성공한 `body` 는 `AppResponse` 이고 그 `data` 가 단건 쓰기
      응답(`data`·`target`·`overwritten`)입니다.
    - 한 번에 반영(검토 항목 일괄 수정): `{target, overwritten}`. 응답이 왔으면 전부 반영된 것입니다.
    """
    if "status" not in item:
        return {"status": 200, "body": None, "overwritten": item.get("overwritten")}
    body = item.get("body")
    written = body.get("data") if isinstance(body, Mapping) else None
    overwritten = written.get("overwritten") if isinstance(written, Mapping) else None
    return {**item, "overwritten": overwritten}


def _fields(*lists: Any) -> tuple[str, ...]:
    """덮어쓴 필드 이름을 처음 나온 순서대로 한 번씩 모읍니다."""
    found = (str(each) for one in lists if isinstance(one, list) for each in one)
    return tuple(dict.fromkeys(found))
