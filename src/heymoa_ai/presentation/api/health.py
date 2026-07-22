"""liveness probe. 인증 없이 열어둡니다. 내부 네트워크에서만 닿습니다."""

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(tags=["Health"])


class Health(BaseModel):
    status: str


@router.get("/health")
async def health() -> Health:
    return Health(status="ok")
