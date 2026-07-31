"""웹 표면만 세우는 앱. 조립도 DB도 LLM도 없이 라우트를 돌립니다.

`create_app`이 서비스를 인자로 받는 이유가 이것입니다 — 여기서 대역을 넣습니다.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI

from heymoa.application.dto.analysis_job import AnalysisJob
from heymoa.application.policies.callback import TrustedOrigins
from heymoa.domain.value_objects.approval import ApprovalDecision
from heymoa.presentation.app import create_app
from heymoa.presentation.dependencies import STATE_KEY
from heymoa.presentation.services import Services

__all__ = ["Analyze", "Approve", "SERVER_ORIGIN", "app_with"]

SERVER_ORIGIN = "http://server"
TOKEN = "internal-token"  # noqa: S105 — 테스트용 자리표시자입니다


class Analyze:
    """분석 서비스 자리입니다. 맡은 잡만 쌓습니다."""

    def __init__(self, breaks: bool = False) -> None:
        self.jobs: list[AnalysisJob] = []
        self.breaks = breaks

    async def __call__(self, job: AnalysisJob) -> None:
        if self.breaks:
            raise RuntimeError("분석이 죽었습니다")
        self.jobs.append(job)


class Approve:
    """승인 서비스 자리입니다. 받은 결정만 쌓습니다."""

    def __init__(self) -> None:
        self.decisions: list[tuple[str, str, ApprovalDecision]] = []

    async def __call__(self, chat_id: str, approval_id: str, decision: ApprovalDecision) -> None:
        self.decisions.append((chat_id, approval_id, decision))


def app_with(
    *,
    analyze: Any = None,
    chat: Any = None,
    approve: Any = None,
    origins: tuple[str, ...] = (SERVER_ORIGIN,),
) -> FastAPI:
    """라우트만 도는 앱입니다.

    서비스를 직접 꽂습니다. `ASGITransport`가 lifespan을 안 돌려서, 여는 자리에만
    맡기면 라우트가 빈 상태를 봅니다. 조립이 서비스를 어떻게 채우는지는 여기 관심이 아닙니다.
    """
    services = Services(
        analyze=analyze or Analyze(),  # type: ignore[arg-type]
        chat=chat,
        approve=approve or Approve(),  # type: ignore[arg-type]
        callback_origins=TrustedOrigins.of(origins, TOKEN),
    )

    @asynccontextmanager
    async def open_services() -> AsyncGenerator[Services]:
        yield services

    app = create_app(open_services)
    setattr(app.state, STATE_KEY, services)
    return app
