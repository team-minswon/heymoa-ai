"""FastAPI 라우터. 내부 경로는 전부 /internal/v1/ 아래에 둡니다."""

from enum import Enum

from fastapi import APIRouter

from heymoa_ai.presentation.schemas.errors import ErrorResponse

__all__ = ["internal_router"]


def internal_router(*, tags: list[str | Enum]) -> APIRouter:
    """내부 API 라우터.

    prefix와 400 응답 문서화를 여기 한 곳에 둡니다. 엔드포인트 데코레이터에
    responses를 손으로 붙이면 실제 응답과 금방 어긋납니다.
    """
    return APIRouter(
        prefix="/internal/v1",
        tags=tags,
        responses={400: {"model": ErrorResponse, "description": "payload 검증 실패"}},
    )
