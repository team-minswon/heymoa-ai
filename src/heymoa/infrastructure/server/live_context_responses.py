"""heymoa-server 응답을 읽고 실패를 우리 말로 바꿉니다."""

from collections.abc import Mapping

import httpx
from pydantic import BaseModel, ValidationError

from heymoa.application.dto.live_dispatch import (
    ApplyResult,
)
from heymoa.application.interfaces.live.errors import (
    LiveAuthError,
    LiveContextError,
    LiveContractError,
)
from heymoa.domain.value_objects.live_dispatch import ApplyStatus
from heymoa.infrastructure.server.schemas.live_context import (
    AppErrorResponse,
)

type ErrorCodes = Mapping[int, frozenset[str]]
MAX_CONTEXT_SEGMENTS = 40
"""snapshot 요청에 실을 이전 전사의 개수입니다.

**공개합니다.** 검증 harness가 같은 값을 써야 실제 배포 조건으로 재집니다 — 더 넓게 주면
shortlist와 렌더 입력이 실제보다 넓어져 평가가 거짓이 됩니다.
"""
_READ_ERROR_CODES: ErrorCodes = {
    400: frozenset({"BAD_REQUEST"}),
    401: frozenset({"UNAUTHORIZED"}),
}
_APPLY_ERROR_CODES: ErrorCodes = {
    **_READ_ERROR_CODES,
    404: frozenset({"NOTE_NOT_FOUND", "CONTEXT_RUN_NOT_FOUND"}),
}
_TERMINAL_ERROR_STATUSES = {
    (409, "CONTEXT_SNAPSHOT_STALE"): ApplyStatus.REJECTED_STALE,
    (422, "CONTEXT_APPLY_INVALID"): ApplyStatus.REJECTED_INVALID,
}


__all__ = ["failure", "input_run_key", "parse", "read", "require_error", "terminal_error"]


def read[B: BaseModel](
    response: httpx.Response,
    path: str,
    body_type: type[B],
    server_failure_type: type[LiveContextError],
    error_codes: ErrorCodes,
) -> B:
    if response.status_code >= 500:
        raise server_failure_type(f"{path}: server가 일시적으로 실패했습니다")
    if response.status_code != 200:
        code = parse(response, path, AppErrorResponse).error.code
        if code not in error_codes.get(response.status_code, frozenset()):
            raise LiveContractError(f"{path}: HTTP status와 error.code가 계약과 다릅니다")
        if response.status_code == 401:
            raise LiveAuthError(f"{path}: 인증에 실패했습니다")
        raise LiveContractError(f"{path}: server가 요청 계약을 거부했습니다")
    return parse(response, path, body_type)


def require_error(response: httpx.Response, path: str, expected_code: str) -> None:
    code = parse(response, path, AppErrorResponse).error.code
    if code != expected_code:
        raise LiveContractError(f"{path}: HTTP status와 error.code가 계약과 다릅니다")


def terminal_error(response: httpx.Response, path: str) -> ApplyResult | None:
    if response.status_code not in {409, 422}:
        return None
    code = parse(response, path, AppErrorResponse).error.code
    status = _TERMINAL_ERROR_STATUSES.get((response.status_code, code))
    return ApplyResult(status, code) if status is not None else None


def parse[B: BaseModel](response: httpx.Response, path: str, body_type: type[B]) -> B:
    try:
        return body_type.model_validate_json(response.content, strict=True)
    except (ValidationError, ValueError) as error:
        raise LiveContractError(failure(path, error)) from error


def failure(path: str, error: BaseException) -> str:
    return f"{path}: {type(error).__name__}"


def input_run_key(run_key: str) -> str:
    if not isinstance(run_key, str) or not 1 <= len(run_key) <= 64:
        raise LiveContractError("runKey가 opaque wire 계약과 다릅니다")
    if any(
        not (character.isascii() and (character.isalnum() or character in "_-"))
        for character in run_key
    ):
        raise LiveContractError("runKey가 opaque wire 계약과 다릅니다")
    return run_key
