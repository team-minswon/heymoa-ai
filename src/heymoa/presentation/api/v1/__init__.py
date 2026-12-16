"""계약 v1 의 라우트입니다."""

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
"""앱에 늘 붙는 v1 라우터입니다."""

LAB_ROUTERS = (prompt_router.lab_router,)
"""lab 에서만 붙는 쓰기 경로입니다."""

__all__ = ["LAB_ROUTERS", "PREFIX", "ROUTERS", "internal_router"]
