"""FastAPI 기본 검증 응답(422 + detail 배열)을 계약의 400 + ErrorResponse로 바꿉니다."""

import logging
from typing import Any, cast

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.requests import Request
from starlette.status import HTTP_400_BAD_REQUEST

from heymoa_ai.platform.web.errors.codes import INVALID_REQUEST
from heymoa_ai.platform.web.errors.schemas import ErrorResponse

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
    #
    # **`loc`과 `msg`만 담습니다. 그래서 validator가 메시지에 값을 끼우면 안 됩니다.**
    # pydantic은 입력값을 `msg`가 아니라 `input`에 따로 담으므로 내장 오류는 안전한데,
    # 우리가 쓰는 `ValueError`는 우리가 문구를 정합니다. 여기 로그는 CloudWatch에 30일
    # 남으므로 `?token=…`이 붙은 URL이 한 번 새면 회수할 방법이 없습니다.
    # `schemas/analyses.py`의 두 validator가 실제로 그랬습니다.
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

    # FastAPI가 스키마를 바꾸는 자리로 인스턴스 메서드 교체만 제공합니다. 서브클래싱은
    # `create_app`이 내는 타입을 바꾸고, 미들웨어로는 이미 만들어진 스키마를 못 고칩니다.
    app.openapi = openapi  # type: ignore[method-assign]
