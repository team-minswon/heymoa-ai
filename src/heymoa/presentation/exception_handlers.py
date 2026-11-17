"""실패를 계약의 오류 본문과 상태 코드로 바꿉니다."""

import logging
from dataclasses import dataclass
from typing import Any, cast

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.requests import Request
from starlette.status import (
    HTTP_400_BAD_REQUEST,
    HTTP_401_UNAUTHORIZED,
    HTTP_404_NOT_FOUND,
    HTTP_422_UNPROCESSABLE_CONTENT,
    HTTP_424_FAILED_DEPENDENCY,
    HTTP_429_TOO_MANY_REQUESTS,
    HTTP_500_INTERNAL_SERVER_ERROR,
    HTTP_503_SERVICE_UNAVAILABLE,
)
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from heymoa.application.policies.failures import (
    CAPACITY,
    DRAINING,
    INTERNAL,
    NOT_FOUND,
    TITLE_UNAVAILABLE,
    code_of,
)
from heymoa.application.services.failure_sites import failure_where
from heymoa.domain.exceptions import (
    CapacityError,
    DomainError,
    SearchLimitError,
    SearchUnavailableError,
)
from heymoa.presentation.internal_auth import InternalTokenRejectedError
from heymoa.presentation.schemas.errors import ErrorResponse

__all__ = [
    "INVALID_REQUEST",
    "SEARCH_UNAVAILABLE",
    "UNAUTHORIZED",
    "install",
]

INVALID_REQUEST = "INVALID_REQUEST"
"""요청 검증 실패에 쓰는 오류 코드입니다."""

SEARCH_UNAVAILABLE = "SEARCH_UNAVAILABLE"
"""검색 경로에서만 내는 오류 코드입니다."""

UNAUTHORIZED = "UNAUTHORIZED"
"""내부 토큰이 없거나 틀렸을 때의 오류 코드입니다. 어느 쪽인지는 응답에 싣지 않습니다."""

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _Reply:
    status: int
    code: str


_DOMAIN_STATUS = {
    NOT_FOUND: HTTP_404_NOT_FOUND,
    DRAINING: HTTP_503_SERVICE_UNAVAILABLE,
    CAPACITY: HTTP_429_TOO_MANY_REQUESTS,
    TITLE_UNAVAILABLE: HTTP_422_UNPROCESSABLE_CONTENT,
}
"""`DomainError` 코드별 HTTP 상태입니다. 표에 없으면 500 입니다."""


def _describe_errors(exc: RequestValidationError) -> str:
    """어느 필드가 왜 걸렸는지 한 줄로 합칩니다."""
    return "; ".join(
        f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}" for error in exc.errors()
    )


def _error_response(code: str, message: str, status: int) -> JSONResponse:
    return JSONResponse(
        status_code=status, content=ErrorResponse(code=code, message=message).model_dump()
    )


async def _reject_invalid(request: Request, exc: Exception) -> JSONResponse:
    """검증 실패 이유를 로그에 남기고 400 으로 답합니다."""
    reason = _describe_errors(cast(RequestValidationError, exc))
    logger.warning("요청 검증에 실패했습니다: %s %s %s", request.method, request.url.path, reason)
    return _error_response(INVALID_REQUEST, reason, HTTP_400_BAD_REQUEST)


async def _reject_unauthorized(request: Request, exc: Exception) -> JSONResponse:
    logger.warning(
        "내부 토큰을 확인하지 못했습니다: %s %s %s", request.method, request.url.path, exc
    )
    return _error_response(UNAUTHORIZED, "내부 토큰이 필요합니다", HTTP_401_UNAUTHORIZED)


async def _reply(request: Request, exc: Exception) -> JSONResponse:
    """도메인 실패를 계약의 코드와 상태로 답합니다. 바깥 예외를 옮긴 것이면 원인 위치를 로그에 남깁니다."""
    reply = _reply_for(cast(DomainError, exc))
    cause = exc.__cause__
    if cause is None:
        logger.info("요청을 처리하지 못했습니다: %s %s %s", request.url.path, reply.code, exc)
    else:
        logger.warning(
            "요청을 처리하지 못했습니다: %s %s cause=%s %s",
            request.url.path,
            reply.code,
            type(cause).__name__,
            failure_where(cause),
        )
    response = _error_response(reply.code, str(exc) or reply.code, reply.status)
    if isinstance(exc, CapacityError):
        response.headers["Retry-After"] = str(exc.retry_after)
    return response


class _ReplyUnexpected:
    """처리기가 받지 못한 예외를 계약 모양의 500 으로 답하는 ASGI 미들웨어입니다.

    로그와 본문 모두 예외 메시지를 싣지 않습니다. 응답이 이미 나간 뒤의 예외는 그대로 올립니다.
    """

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        started = False

        async def tracked(message: Message) -> None:
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await self._app(scope, receive, tracked)
        except Exception as error:
            if started:
                raise
            logger.error(
                "요청 처리 중 예상 못 한 실패: %s %s error_type=%s %s",
                scope["method"],
                scope["path"],
                type(error).__name__,
                failure_where(error),
            )
            response = _error_response(
                INTERNAL, "요청을 처리하지 못했습니다.", HTTP_500_INTERNAL_SERVER_ERROR
            )
            await response(scope, receive, send)


_SEARCH_REPLIES: tuple[tuple[type[DomainError], _Reply], ...] = (
    (SearchUnavailableError, _Reply(HTTP_424_FAILED_DEPENDENCY, SEARCH_UNAVAILABLE)),
    (SearchLimitError, _Reply(HTTP_400_BAD_REQUEST, INVALID_REQUEST)),
)
"""검색 실패 예외별 상태와 코드입니다."""


def _reply_for(exc: DomainError) -> _Reply:
    for kind, reply in _SEARCH_REPLIES:
        if isinstance(exc, kind):
            return reply
    code = code_of(exc)
    return _Reply(_DOMAIN_STATUS.get(code, HTTP_500_INTERNAL_SERVER_ERROR), code)


def install(app: FastAPI) -> None:
    """예외 처리기와 미들웨어를 걸고, 문서에서 기본 422 를 뺍니다."""
    app.add_exception_handler(RequestValidationError, _reject_invalid)
    app.add_exception_handler(DomainError, _reply)
    app.add_exception_handler(InternalTokenRejectedError, _reject_unauthorized)
    app.add_middleware(_ReplyUnexpected)
    _hide_default_422(app)


def _hide_default_422(app: FastAPI) -> None:
    """OpenAPI 문서에서 설명이 `Validation Error` 인 기본 422 만 뺍니다."""
    build = app.openapi

    def openapi() -> dict[str, Any]:
        schema = build()
        for operations in schema.get("paths", {}).values():
            for operation in operations.values():
                responses = operation.get("responses", {})
                if responses.get("422", {}).get("description") == "Validation Error":
                    responses.pop("422")
        app.openapi_schema = schema
        return schema

    app.openapi = openapi  # type: ignore[method-assign]
