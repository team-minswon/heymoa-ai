"""FastAPI 기본 검증 응답(422 + detail 배열)을 계약의 400 + ErrorResponse로 바꿉니다."""

import logging
from typing import Any, cast

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.requests import Request
from starlette.status import HTTP_400_BAD_REQUEST

from heymoa_ai.application.errors import INVALID_REQUEST
from heymoa_ai.presentation.schemas.errors import ErrorResponse

__all__ = ["hide_default_422", "validation_error_handler"]

logger = logging.getLogger(__name__)


def _describe(exc: RequestValidationError) -> str:
    """어느 필드가 왜 걸렸는지 한 줄로 합칩니다. pydantic 원본 구조는 밖으로 내보내지 않습니다."""
    return "; ".join(
        f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}" for error in exc.errors()
    )


async def validation_error_handler(request: Request, exc: Exception) -> JSONResponse:
    # starlette의 handler 시그니처가 Exception을 요구해서 여기서 좁힙니다.
    validation = cast(RequestValidationError, exc)
    reason = _describe(validation)
    # **이유를 로그에도 남깁니다.** 응답 본문으로만 나가면 400을 받은 쪽만 이유를 알고,
    # 우리는 접근 로그의 `400`만 보고 무엇이 틀렸는지 추측하게 됩니다.
    # `msg`와 `loc`만 담기고 입력값은 안 담겨서 전사나 시크릿이 새지 않습니다.
    logger.warning("요청 검증에 실패했습니다: %s %s %s", request.method, request.url.path, reason)
    body = ErrorResponse(code=INVALID_REQUEST, message=reason)
    return JSONResponse(status_code=HTTP_400_BAD_REQUEST, content=body.model_dump())


def hide_default_422(app: FastAPI) -> None:
    """FastAPI가 자동으로 넣는 422를 문서에서 뺍니다. handler가 400으로 바꿔서 나갈 일이 없습니다."""
    build = app.openapi

    def openapi() -> dict[str, Any]:
        schema = build()
        for operations in schema.get("paths", {}).values():
            for operation in operations.values():
                operation.get("responses", {}).pop("422", None)
        app.openapi_schema = schema
        return schema

    app.openapi = openapi  # type: ignore[method-assign]
