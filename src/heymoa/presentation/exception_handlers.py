"""실패를 계약의 본문으로 바꿉니다. 라우트가 응답을 손으로 만들지 않습니다.

FastAPI 기본값은 검증 실패를 422에 `detail` 배열로 냅니다. 계약은 400에 `{code, message}`라
그대로 두면 server가 이 엔드포인트의 에러 모델대로 파싱하지 못합니다.
"""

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
"""검증 실패 전용입니다. 도메인 실패의 코드 표는 `policies/failures.py`입니다."""

SEARCH_UNAVAILABLE = "SEARCH_UNAVAILABLE"
"""검색 경로에서만 냅니다. `policies/failures.py` 의 표는 채팅 프레임과 공용이라 거기 두지 않습니다."""

UNAUTHORIZED = "UNAUTHORIZED"
"""내부 토큰이 없거나 틀렸습니다. 어느 쪽인지는 응답에 싣지 않습니다."""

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
"""`DomainError` 는 SSE·callback 과 같은 코드를 내야 해서 코드를 `code_of` 가 정하고 상태만 이 표가 정합니다.
나머지는 500입니다.

`CAPACITY` 가 503 이 아닌 까닭: Service Connect 프록시는 한 태스크에서 5xx 를 30초에 다섯 번 받으면
그 태스크를 30~300초 뺍니다. 바쁜 태스크가 빠지면 남은 자리가 반이 됩니다. `DRAINING` 은 빠지는 게 맞습니다.

`TITLE_UNAVAILABLE` 은 모델 장애여도 422 입니다. 제목은 없어도 되는 부가 기능이라, 게이트웨이가 아플 때
5xx 로 태스크가 프록시에서 빠지면 멀쩡한 채팅까지 자리를 잃습니다.

계약이 승인 재개에서 "`404`만 대기 없음이고 그 밖은 전부 500으로 읽는다"고 정했습니다.
없는 코드를 400으로 내리면 server가 500으로 바꿔서 사용자가 이유를 못 봅니다.
"""


def _describe_errors(exc: RequestValidationError) -> str:
    """어느 필드가 왜 걸렸는지 한 줄로 합칩니다. pydantic 원본 구조는 안 내보냅니다."""
    return "; ".join(
        f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}" for error in exc.errors()
    )


def _error_response(code: str, message: str, status: int) -> JSONResponse:
    return JSONResponse(
        status_code=status, content=ErrorResponse(code=code, message=message).model_dump()
    )


async def _reject_invalid(request: Request, exc: Exception) -> JSONResponse:
    # starlette가 handler 시그니처로 Exception을 요구해서 여기서 좁힙니다.
    reason = _describe_errors(cast(RequestValidationError, exc))
    # 이유를 로그에도 남깁니다. 응답으로만 나가면 400을 받은 쪽만 알고, 우리는 접근 로그의
    # `400`을 보고 무엇이 틀렸는지 추측하게 됩니다.
    #
    # **`loc`과 `msg`만 담습니다. 그래서 validator가 메시지에 값을 끼우면 안 됩니다.**
    # 이 로그는 30일 남아서 `?token=…`이 한 번 새면 회수할 방법이 없습니다.
    logger.warning("요청 검증에 실패했습니다: %s %s %s", request.method, request.url.path, reason)
    return _error_response(INVALID_REQUEST, reason, HTTP_400_BAD_REQUEST)


async def _reject_unauthorized(request: Request, exc: Exception) -> JSONResponse:
    logger.warning(
        "내부 토큰을 확인하지 못했습니다: %s %s %s", request.method, request.url.path, exc
    )
    return _error_response(UNAUTHORIZED, "내부 토큰이 필요합니다", HTTP_401_UNAUTHORIZED)


async def _reply(request: Request, exc: Exception) -> JSONResponse:
    """도메인 실패를 계약의 코드와 상태로 냅니다. 바깥 예외를 옮긴 것이면 원인의 위치를 남깁니다."""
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
    """표에 없는 예외를 계약 모양 500 으로 내고 여기서 끝냅니다. 로그와 본문 모두 예외 메시지를 싣지 않습니다.

    `app.exception_handler(Exception)` 은 응답한 뒤 예외를 다시 올려 uvicorn 이 메시지와 스택을 한 번
    더 찍습니다. 그래서 처리기 대신 순수 ASGI 미들웨어로 받습니다. 응답이 이미 나간 뒤의 예외는 그대로 올립니다.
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
"""검색을 못 쓸 때 5xx 를 내지 않는 까닭은 `CAPACITY` 가 429 인 까닭과 같습니다(`_DOMAIN_STATUS`).
임베딩이 잠깐 멈춘 동안의 검색 실패로 같은 태스크의 채팅·실시간·분석까지 빠지면 안 됩니다."""


def _reply_for(exc: DomainError) -> _Reply:
    for kind, reply in _SEARCH_REPLIES:
        if isinstance(exc, kind):
            return reply
    code = code_of(exc)
    return _Reply(_DOMAIN_STATUS.get(code, HTTP_500_INTERNAL_SERVER_ERROR), code)


def install(app: FastAPI) -> None:
    """handler를 걸고 문서에서 422를 뺍니다.

    FastAPI가 자동으로 넣는 422는 위 handler가 400으로 바꿔서 나갈 일이 없습니다.
    """
    app.add_exception_handler(RequestValidationError, _reject_invalid)
    app.add_exception_handler(DomainError, _reply)
    app.add_exception_handler(InternalTokenRejectedError, _reject_unauthorized)
    app.add_middleware(_ReplyUnexpected)
    _hide_default_422(app)


def _hide_default_422(app: FastAPI) -> None:
    build = app.openapi

    def openapi() -> dict[str, Any]:
        schema = build()
        for operations in schema.get("paths", {}).values():
            for operation in operations.values():
                responses = operation.get("responses", {})
            # 계약이 422 를 쓰는 경로(채팅 제목)는 남깁니다. 기본 422 만 설명이 `Validation Error` 입니다.
            if responses.get("422", {}).get("description") == "Validation Error":
                responses.pop("422")
        app.openapi_schema = schema
        return schema

    # FastAPI가 스키마를 바꾸는 자리로 인스턴스 메서드 교체만 제공합니다. 서브클래싱은
    # `create_app`이 내는 타입을 바꾸고, 미들웨어로는 이미 만들어진 스키마를 못 고칩니다.
    app.openapi = openapi  # type: ignore[method-assign]
