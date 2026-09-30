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
    HTTP_404_NOT_FOUND,
    HTTP_409_CONFLICT,
    HTTP_429_TOO_MANY_REQUESTS,
    HTTP_500_INTERNAL_SERVER_ERROR,
    HTTP_503_SERVICE_UNAVAILABLE,
)
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from heymoa.application.dto.project_analysis.run import ProjectRunConflictError
from heymoa.application.policies.failures import CAPACITY, DRAINING, INTERNAL, NOT_FOUND, code_of
from heymoa.application.services.failure_sites import failure_where
from heymoa.domain.exceptions import CapacityError, DomainError
from heymoa.presentation.schemas.errors import ErrorResponse

__all__ = [
    "INVALID_REQUEST",
    "ProjectAnalysisUnavailableError",
    "install",
]

INVALID_REQUEST = "INVALID_REQUEST"
"""검증 실패 전용입니다. 도메인 실패의 코드 표는 `policies/failures.py`입니다."""

logger = logging.getLogger(__name__)


class ProjectAnalysisUnavailableError(Exception):
    """접수 기록을 조회·복원·저장하지 못했습니다. 계약이 성공 접수로 읽지 않는 503 입니다."""


@dataclass(frozen=True, slots=True)
class _Reply:
    status: int
    code: str
    message: str | None = None
    """없으면 예외 메시지를 싣습니다. 우리 예외의 메시지는 규칙 문장입니다."""


_REPLIES: dict[type[Exception], _Reply] = {
    ProjectRunConflictError: _Reply(HTTP_409_CONFLICT, "PROJECT_ANALYSIS_CONFLICT"),
    ProjectAnalysisUnavailableError: _Reply(
        HTTP_503_SERVICE_UNAVAILABLE,
        "PROJECT_ANALYSIS_UNAVAILABLE",
        "프로젝트 분석 기록을 처리하지 못했습니다.",
    ),
}
"""예외 → 응답 매핑표입니다. 라우트는 잡지 않고 올리며, 새 실패 응답은 여기 한 줄입니다.

`DomainError` 는 SSE·callback 과 같은 코드를 내야 해서 코드를 `code_of` 가 정하고 상태만 아래 표가 정합니다.
"""

_DOMAIN_STATUS = {
    NOT_FOUND: HTTP_404_NOT_FOUND,
    DRAINING: HTTP_503_SERVICE_UNAVAILABLE,
    CAPACITY: HTTP_429_TOO_MANY_REQUESTS,
}
"""나머지는 500입니다.

`CAPACITY` 가 503 이 아닌 까닭: Service Connect 프록시는 한 태스크에서 5xx 를 30초에 다섯 번 받으면
그 태스크를 30~300초 뺍니다. 바쁜 태스크가 빠지면 남은 자리가 반이 됩니다. `DRAINING` 은 빠지는 게 맞습니다.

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


async def _reply(request: Request, exc: Exception) -> JSONResponse:
    """매핑표대로 계약의 코드와 상태를 냅니다. 바깥 예외를 옮긴 것이면 원인의 위치를 남깁니다."""
    reply = _reply_for(exc)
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
    response = _error_response(reply.code, reply.message or str(exc) or reply.code, reply.status)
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


def _reply_for(exc: Exception) -> _Reply:
    if isinstance(exc, DomainError):
        code = code_of(exc)
        return _Reply(_DOMAIN_STATUS.get(code, HTTP_500_INTERNAL_SERVER_ERROR), code)
    return next(reply for kind, reply in _REPLIES.items() if isinstance(exc, kind))


def install(app: FastAPI) -> None:
    """handler를 걸고 문서에서 422를 뺍니다.

    FastAPI가 자동으로 넣는 422는 위 handler가 400으로 바꿔서 나갈 일이 없습니다.
    """
    app.add_exception_handler(RequestValidationError, _reject_invalid)
    app.add_exception_handler(DomainError, _reply)
    for kind in _REPLIES:
        app.add_exception_handler(kind, _reply)
    app.add_middleware(_ReplyUnexpected)
    _hide_default_422(app)


def _hide_default_422(app: FastAPI) -> None:
    build = app.openapi

    def openapi() -> dict[str, Any]:
        schema = build()
        for operations in schema.get("paths", {}).values():
            for operation in operations.values():
                operation.get("responses", {}).pop("422", None)
        app.openapi_schema = schema
        return schema

    # FastAPI가 스키마를 바꾸는 자리로 인스턴스 메서드 교체만 제공합니다. 서브클래싱은
    # `create_app`이 내는 타입을 바꾸고, 미들웨어로는 이미 만들어진 스키마를 못 고칩니다.
    app.openapi = openapi  # type: ignore[method-assign]
