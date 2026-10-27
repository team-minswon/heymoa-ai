"""웹 표면만 세우는 앱. 조립도 DB도 LLM도 없이 라우트를 돌립니다.

`create_app`이 서비스를 인자로 받는 이유가 이것입니다 — 여기서 대역을 넣습니다.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI

from heymoa.application.services.chat.turn_run_service import TurnRunService
from heymoa.presentation.app import create_app
from heymoa.presentation.dependencies import STATE_KEY
from heymoa.presentation.internal_auth import InternalAuth
from heymoa.presentation.schemas.events import entry_of
from heymoa.presentation.services import Services
from tests.doubles.ports import Stream

__all__ = ["app_with"]


def app_with(
    *,
    chat: Any = None,
    turns: TurnRunService | None = None,
    prompts: Any = None,
    titles: Any = None,
    search: Any = None,
    auth: InternalAuth | None = None,
    lab_routes: bool = False,
) -> FastAPI:
    """라우트만 도는 앱입니다.

    서비스를 직접 꽂습니다. `ASGITransport`가 lifespan을 안 돌려서, 여는 자리에만
    맡기면 라우트가 빈 상태를 봅니다. 조립이 서비스를 어떻게 채우는지는 여기 관심이 아닙니다.
    """
    services = Services(
        chat=chat,
        turns=turns or TurnRunService(Stream(), entry_of, turn_timeout_seconds=60.0),
        prompts=prompts,
        titles=titles,
        internal_search=search,
        auth=auth or InternalAuth(),
    )

    @asynccontextmanager
    async def open_services() -> AsyncGenerator[Services]:
        yield services

    app = create_app(open_services, lab_routes=lab_routes)
    setattr(app.state, STATE_KEY, services)
    return app
