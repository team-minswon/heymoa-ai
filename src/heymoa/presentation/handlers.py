"""실패를 계약의 본문으로 바꿉니다. 라우트가 응답을 손으로 만들지 않습니다.

FastAPI 기본값은 검증 실패를 422에 `detail` 배열로 냅니다. 계약은 400에 `{code, message}`라
그대로 두면 server가 이 엔드포인트의 에러 모델대로 파싱하지 못합니다.
"""

import logging
from typing import Any, cast

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.requests import Request
from starlette.status import (
    HTTP_400_BAD_REQUEST,
    HTTP_404_NOT_FOUND,
    HTTP_409_CONFLICT,
    HTTP_500_INTERNAL_SERVER_ERROR,
    HTTP_503_SERVICE_UNAVAILABLE,
)

from heymoa.application.dto.meeting_analysis.run import MeetingRunConflictError
from heymoa.application.dto.project_analysis.run import ProjectRunConflictError
from heymoa.application.policies.failures import DRAINING, NOT_FOUND, code_of
from heymoa.domain.exceptions import DomainError
from heymoa.presentation.schemas.errors import ErrorResponse

__all__ = [
    "INVALID_REQUEST",
    "MeetingAnalysisUnavailableError",
    "ProjectAnalysisUnavailableError",
    "install",
    "validation_error_handler",
]

INVALID_REQUEST = "INVALID_REQUEST"
"""검증 실패 전용입니다. 도메인 실패의 코드 표는 `policies/failures.py`입니다."""

logger = logging.getLogger(__name__)

_STATUS = {NOT_FOUND: HTTP_404_NOT_FOUND, DRAINING: HTTP_503_SERVICE_UNAVAILABLE}
"""나머지는 500입니다.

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


async def validation_error_handler(request: Request, exc: Exception) -> JSONResponse:
    # starlette가 handler 시그니처로 Exception을 요구해서 여기서 좁힙니다.
    reason = _describe_errors(cast(RequestValidationError, exc))
    # 이유를 로그에도 남깁니다. 응답으로만 나가면 400을 받은 쪽만 알고, 우리는 접근 로그의
    # `400`을 보고 무엇이 틀렸는지 추측하게 됩니다.
    #
    # **`loc`과 `msg`만 담습니다. 그래서 validator가 메시지에 값을 끼우면 안 됩니다.**
    # 이 로그는 30일 남아서 `?token=…`이 한 번 새면 회수할 방법이 없습니다.
    logger.warning("요청 검증에 실패했습니다: %s %s %s", request.method, request.url.path, reason)
    return _error_response(INVALID_REQUEST, reason, HTTP_400_BAD_REQUEST)


async def domain_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """도메인 실패를 계약의 코드와 상태로 옮깁니다.

    라우트가 응답을 손으로 만들면 엔드포인트마다 코드와 상태가 갈립니다.
    """
    code = code_of(exc)
    status = _STATUS.get(code, HTTP_500_INTERNAL_SERVER_ERROR)
    logger.info("요청을 처리하지 못했습니다: %s %s %s", request.url.path, code, exc)
    return _error_response(code, str(exc) or code, status)


class MeetingAnalysisUnavailableError(Exception):
    """접수 기록을 읽거나 저장하지 못했습니다."""


async def meeting_analysis_error_handler(request: Request, exc: Exception) -> JSONResponse:
    if isinstance(exc, MeetingRunConflictError):
        return _error_response("MEETING_ANALYSIS_CONFLICT", str(exc), HTTP_409_CONFLICT)
    return _error_response(
        "MEETING_ANALYSIS_UNAVAILABLE",
        "회의 분석 기록을 처리하지 못했습니다.",
        HTTP_503_SERVICE_UNAVAILABLE,
    )


class ProjectAnalysisUnavailableError(Exception):
    """접수 기록을 읽거나 저장하지 못했습니다."""


async def project_analysis_error_handler(request: Request, exc: Exception) -> JSONResponse:
    if isinstance(exc, ProjectRunConflictError):
        return _error_response("PROJECT_ANALYSIS_CONFLICT", str(exc), HTTP_409_CONFLICT)
    return _error_response(
        "PROJECT_ANALYSIS_UNAVAILABLE",
        "프로젝트 분석 기록을 처리하지 못했습니다.",
        HTTP_503_SERVICE_UNAVAILABLE,
    )


def install(app: FastAPI) -> None:
    """handler를 걸고 문서에서 422를 뺍니다.

    FastAPI가 자동으로 넣는 422는 위 handler가 400으로 바꿔서 나갈 일이 없습니다.
    """
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(DomainError, domain_error_handler)
    app.add_exception_handler(MeetingRunConflictError, meeting_analysis_error_handler)
    app.add_exception_handler(MeetingAnalysisUnavailableError, meeting_analysis_error_handler)
    app.add_exception_handler(ProjectRunConflictError, project_analysis_error_handler)
    app.add_exception_handler(ProjectAnalysisUnavailableError, project_analysis_error_handler)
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
