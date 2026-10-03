"""liveness probe. 인증 없이 열어둡니다. 내부 네트워크에서만 닿습니다.

버전을 안 붙입니다. 계약이 아니라 배포가 쓰는 것이라 `/internal/v1` 밖입니다.
"""

from fastapi import APIRouter
from pydantic import BaseModel

__all__ = ["Health", "router"]

router = APIRouter(tags=["Health"])


class Health(BaseModel):
    status: str


@router.get("/health")
async def health() -> Health:
    return Health(status="ok")
