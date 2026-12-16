"""인증 없이 여는 liveness 확인 경로입니다."""

from fastapi import APIRouter
from pydantic import BaseModel

__all__ = ["Health", "router"]

router = APIRouter(tags=["Health"])


class Health(BaseModel):
    status: str


@router.get("/health")
async def health() -> Health:
    return Health(status="ok")
