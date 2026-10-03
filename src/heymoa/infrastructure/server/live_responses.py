"""heymoa-server 응답을 읽고 실패를 우리 말로 바꿉니다."""

from collections.abc import Mapping

import httpx
from pydantic import BaseModel, ValidationError

from heymoa.application.dto.live.dispatch import (
    ApplyResultDto,
)
from heymoa.application.identifiers.tsid import validate_tsid_wire
from heymoa.application.interfaces.live.errors import (
    LiveAuthError,
    LiveContextError,
    LiveContractError,
)
from heymoa.domain.value_objects.live_dispatch import ApplyStatus
from heymoa.infrastructure.server.schemas.envelope import AppErrorResponse

type ErrorCodes = Mapping[int, frozenset[str]]
_TERMINAL_ERROR_STATUSES = {
    (422, "CONTEXT_APPLY_INVALID"): ApplyStatus.REJECTED_INVALID,
}
"""apply(PUT) 의 거절은 이 짝 하나입니다. 회수(GET) 의 거절은 APP-549 부터 200 본문에
`rejectionReason` 으로 오고, 그것은 `HttpLiveClient.recover_run` 이 읽습니다."""


__all__ = [
    "failure_message",
    "to_wire_run_id",
    "parse_body",
    "read_success",
    "require_error_code",
    "terminal_result",
]


def read_success[B: BaseModel](
    response: httpx.Response,
    path: str,
    body_type: type[B],
    server_failure_type: type[LiveContextError],
    error_codes: ErrorCodes,
) -> B:
    if response.status_code >= 500:
        raise server_failure_type(
            f"{path}: server가 일시적으로 실패했습니다", status=response.status_code
        )
    if response.status_code != 200:
        code = parse_body(response, path, AppErrorResponse).error.code
        if code not in error_codes.get(response.status_code, frozenset()):
            raise LiveContractError(f"{path}: HTTP status와 error.code가 계약과 다릅니다")
        if response.status_code == 401:
            raise LiveAuthError(f"{path}: 인증에 실패했습니다")
        raise LiveContractError(f"{path}: server가 요청 계약을 거부했습니다")
    return parse_body(response, path, body_type)


def require_error_code(response: httpx.Response, path: str, expected_code: str) -> None:
    code = parse_body(response, path, AppErrorResponse).error.code
    if code != expected_code:
        raise LiveContractError(f"{path}: HTTP status와 error.code가 계약과 다릅니다")


def terminal_result(response: httpx.Response, path: str) -> ApplyResultDto | None:
    if response.status_code != 422:
        return None
    code = parse_body(response, path, AppErrorResponse).error.code
    status = _TERMINAL_ERROR_STATUSES.get((response.status_code, code))
    return ApplyResultDto(status, code) if status is not None else None


def parse_body[B: BaseModel](response: httpx.Response, path: str, body_type: type[B]) -> B:
    try:
        return body_type.model_validate_json(response.content, strict=True)
    except (ValidationError, ValueError) as error:
        raise LiveContractError(failure_message(path, error)) from error


def failure_message(path: str, error: BaseException) -> str:
    return f"{path}: {type(error).__name__}"


def to_wire_run_id(run_key: str) -> str:
    """runId 는 URL path 에 나가는 외부 식별자라 TSID 13자입니다 (docs `adr/0001`)."""
    try:
        return validate_tsid_wire(run_key)
    except (TypeError, ValueError) as error:
        raise LiveContractError("runId가 canonical TSID가 아닙니다") from error
