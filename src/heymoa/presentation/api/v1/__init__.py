"""계약 v1의 라우트. 엔드포인트 하나가 파일 하나입니다."""

from heymoa.presentation.api.v1 import agent_chats, analyses, meeting_analyses, project_analyses
from heymoa.presentation.api.v1.router import PREFIX, internal_router

ROUTERS = (analyses.router, agent_chats.router, meeting_analyses.router, project_analyses.router)
"""`app.py`가 이 목록을 답니다. 라우트를 늘릴 때 진입점을 안 고칩니다."""

__all__ = ["PREFIX", "ROUTERS", "internal_router"]
