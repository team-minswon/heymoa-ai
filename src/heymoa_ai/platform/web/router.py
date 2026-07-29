"""내부 API 라우터. 경로는 전부 `/internal/v1/` 아래에 둡니다.

**두 슬라이스가 같이 씁니다.** prefix와 400 응답 문서화를 여기 한 곳에 두는 이유는,
엔드포인트 데코레이터에 `responses`를 손으로 붙이면 실제 응답과 금방 어긋나기 때문입니다.
"""

from enum import Enum

from fastapi import APIRouter

from heymoa_ai.platform.web.errors.schemas import ErrorResponse

__all__ = ["internal_router"]


def internal_router(*, tags: list[str | Enum]) -> APIRouter:
    return APIRouter(
        prefix="/internal/v1",
        tags=tags,
        responses={400: {"model": ErrorResponse, "description": "payload 검증 실패"}},
    )
