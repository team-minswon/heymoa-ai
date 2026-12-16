"""`/internal/v1/` 아래 내부 API 라우터를 만듭니다."""

from collections.abc import Sequence
from enum import Enum

from fastapi import APIRouter
from fastapi.params import Depends

from heymoa.presentation.schemas.errors import ErrorResponse

__all__ = ["PREFIX", "internal_router"]

PREFIX = "/internal/v1"


def internal_router(*, tags: list[str | Enum], dependencies: Sequence[Depends] = ()) -> APIRouter:
    """prefix 와 400 응답 문서를 붙인 라우터를 만듭니다.

    Args:
        dependencies: 모든 경로에 걸 의존입니다. 호출자 확인을 여기에 겁니다.
    """
    return APIRouter(
        prefix=PREFIX,
        tags=tags,
        dependencies=list(dependencies),
        responses={400: {"model": ErrorResponse, "description": "payload 검증 실패"}},
    )
