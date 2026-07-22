"""검증 실패 응답을 계약 형태로 바꾼다.

FastAPI 기본은 `422 {"detail": [...]}`인데 계약은 `400 {"code", "message"}`다.
그대로 두면 server가 계약대로 생성한 클라이언트가 이 응답을 못 읽는다.
"""

from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

__all__ = ["ErrorResponse", "install_error_handlers"]

INVALID_REQUEST = "INVALID_REQUEST"


class ErrorResponse(BaseModel):
    code: str
    message: str


def _summarize(exc: RequestValidationError) -> str:
    """어느 필드가 왜 틀렸는지 남긴다. 이게 없으면 server 쪽에서 원인을 못 찾는다."""
    parts = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error["loc"] if part != "body")
        parts.append(f"{location}: {error['msg']}" if location else error["msg"])
    return "; ".join(parts)


def _hide_default_422(app: FastAPI) -> None:
    """FastAPI가 자동으로 넣는 422를 문서에서 뺀다. 실제로는 400만 나간다."""
    build = app.openapi

    def openapi() -> dict[str, Any]:
        schema = build()
        for operations in schema.get("paths", {}).values():
            for operation in operations.values():
                operation.get("responses", {}).pop("422", None)
        app.openapi_schema = schema
        return schema

    app.openapi = openapi  # type: ignore[method-assign]


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(RequestValidationError)
    async def _on_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=ErrorResponse(code=INVALID_REQUEST, message=_summarize(exc)).model_dump(),
        )

    _hide_default_422(app)


VALIDATION_RESPONSE: dict[int | str, dict[str, object]] = {
    status.HTTP_400_BAD_REQUEST: {"model": ErrorResponse, "description": "payload 검증 실패"}
}
"""라우터에 붙여서 OpenAPI 문서에도 400이 뜨게 한다."""
