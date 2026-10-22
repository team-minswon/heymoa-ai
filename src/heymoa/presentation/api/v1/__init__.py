"""계약 v1의 라우트. 엔드포인트 하나가 파일 하나입니다."""

from heymoa.presentation.api.v1 import (
    agent_chat_router,
    chat_title_router,
    prompt_router,
    search_router,
)
from heymoa.presentation.api.v1.router import PREFIX, internal_router

ROUTERS = (
    agent_chat_router.router,
    chat_title_router.router,
    prompt_router.router,
    search_router.router,
)
"""`app.py`가 이 목록을 답니다. 라우트를 늘릴 때 진입점을 안 고칩니다."""

LAB_ROUTERS = (prompt_router.lab_router,)
"""lab 에서만 붙는 쓰기 경로입니다(`LAB_ROUTES_ENABLED`)."""

__all__ = ["LAB_ROUTERS", "PREFIX", "ROUTERS", "internal_router"]
