"""에이전트 내부 경로(`/internal/v1/**`)의 읽기·쓰기를 부르는 어댑터를 담습니다."""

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
from heymoa.infrastructure.server.read_retry import get_with_retry

__all__ = ["AgentApi", "AgentApiError", "AgentApiFailure", "WriteOutcome"]

_TSID = re.compile(CANONICAL_TSID)
"""server id 의 모양(13자리 TSID)입니다."""
_LABEL = re.compile(r"^[A-Z0-9]{1,8}$")
"""정규화된 화자 라벨의 모양입니다."""
_WORKSPACE = "workspace_id"
"""턴에서만 채우는 워크스페이스 경로 자리 이름입니다."""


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
    """이 대화 턴이 server 에 없습니다(끝났거나 다른 사람의 턴)."""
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
    "WORKSPACE_NOT_FOUND": AgentApiFailure.SCOPE_DENIED,
}


class AgentApiError(Exception):
    def __init__(self, failure: AgentApiFailure, detail: str = "") -> None:
        super().__init__(failure.value)
        self.failure = failure
        self.detail = detail
        """server 가 준 오류 코드와 문구입니다."""


@dataclass(frozen=True, slots=True)
class WriteOutcome:
    data: Any
    """쓰기 뒤 대상의 모습입니다."""
    target_kind: str
    target_id: str
    overwritten: tuple[str, ...] = ()
    """승인 뒤 사람이 바꾼 것을 덮어쓴 필드입니다."""
    items: tuple[Mapping[str, Any], ...] = ()
    """일괄 쓰기의 항목별 결과(`status`·`body`)입니다."""


class AgentApi:
    def __init__(self, client: httpx.AsyncClient, retry: ServerReadRetryPolicy | None) -> None:
        self._client = client
        self._retry = retry

    async def read(
        self,
        template: str,
        turn: ChatTurn,
        ids: Mapping[str, Any] | None = None,
        **params: str | int | bool | list[str],
    ) -> Any:
        """에이전트 읽기 경로 하나를 읽어 봉투의 `data` 를 돌려줍니다."""
        path = _path(template, turn, ids or {})
        query = {"requestedBy": turn.requested_by_user_id, "turnId": turn.turn_id, **params}
        try:
            response = await get_with_retry(
                self._client,
                path,
                self._retry,
                params=_wire(query),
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
        """승인된 쓰기 하나를 보냅니다. 다시 보내지 않습니다."""
        path = _path(template, turn, ids)
        query = {"approvalId": approval_id, "requestedBy": turn.requested_by_user_id}
        try:
            response = await self._client.request(
                method,
                path,
                params=query,
                json=body,
                follow_redirects=False,
            )
        except httpx.RequestError as error:
            raise AgentApiError(AgentApiFailure.UNAVAILABLE) from error
        return _outcome(_data(response))


def _path(template: str, turn: ChatTurn, ids: Mapping[str, Any]) -> str:
    """경로 템플릿의 자리를 채웁니다.

    자리마다 계약의 모양(TSID, 화자 라벨)을 검사하고 퍼센트 인코딩합니다. 워크스페이스는 턴에서만 채웁니다.

    Raises:
        AgentApiError: 모양이 틀린 id 가 있거나 자리가 비었을 때입니다(`INVALID_REQUEST`).
    """
    values: dict[str, str] = {}
    for _, field, _, _ in Formatter().parse(template):
        if not field:
            continue
        if field == _WORKSPACE:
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
    """일괄 응답의 항목 하나를 `status`·`body`·`overwritten` 으로 맞춥니다.

    항목마다 따로 반영한 응답은 `{status, body}`, 한 번에 반영한 응답은 `{target, overwritten}` 입니다.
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
