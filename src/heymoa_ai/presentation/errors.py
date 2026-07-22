"""FastAPI 기본 검증 응답(422 + detail 배열)을 계약의 400 + ErrorResponse로 바꿉니다."""

from typing import Any, cast

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.requests import Request
from starlette.status import HTTP_400_BAD_REQUEST

from heymoa_ai.application.errors import INVALID_REQUEST
from heymoa_ai.presentation.schemas.errors import ErrorResponse

__all__ = ["hide_default_422", "validation_error_handler"]


def _describe(exc: RequestValidationError) -> str:
    """어느 필드가 왜 걸렸는지 한 줄로 합칩니다. pydantic 원본 구조는 밖으로 내보내지 않습니다."""
    return "; ".join(
        f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}" for error in exc.errors()
    )


async def validation_error_handler(request: Request, exc: Exception) -> JSONResponse:
    # starlette의 handler 시그니처가 Exception을 요구해서 여기서 좁힙니다.
    validation = cast(RequestValidationError, exc)
    body = ErrorResponse(code=INVALID_REQUEST, message=_describe(validation))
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
