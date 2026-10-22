"""내부 API 라우터. 경로는 전부 `/internal/v1/` 아래입니다.

prefix와 400 응답 문서화를 한 곳에 둡니다. 엔드포인트마다 `responses`를 손으로 붙이면
실제 응답과 금방 어긋납니다.
"""

from collections.abc import Sequence
from enum import Enum

from fastapi import APIRouter
from fastapi.params import Depends

from heymoa.presentation.schemas.errors import ErrorResponse

__all__ = ["PREFIX", "internal_router"]

PREFIX = "/internal/v1"


def internal_router(*, tags: list[str | Enum], dependencies: Sequence[Depends] = ()) -> APIRouter:
    """`dependencies` 로 호출자 확인을 겁니다. 경로마다 손으로 붙이면 빠뜨린 경로가 열립니다."""
    return APIRouter(
        prefix=PREFIX,
        tags=tags,
        dependencies=list(dependencies),
        responses={400: {"model": ErrorResponse, "description": "payload 검증 실패"}},
    )
