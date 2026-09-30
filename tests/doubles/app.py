"""웹 표면만 세우는 앱. 조립도 DB도 LLM도 없이 라우트를 돌립니다.

`create_app`이 서비스를 인자로 받는 이유가 이것입니다 — 여기서 대역을 넣습니다.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI

from heymoa.application.policies.callback import TrustedOrigins
from heymoa.application.services.turn_runs import TurnRuns
from heymoa.presentation.app import create_app
from heymoa.presentation.dependencies import STATE_KEY
from heymoa.presentation.schemas.events import entry_of
from heymoa.presentation.services import Services
from tests.doubles.ports import Stream

__all__ = ["SERVER_ORIGIN", "app_with", "settled"]

SERVER_ORIGIN = "http://server"
TOKEN = "internal-token"  # noqa: S105 — 테스트용 자리표시자입니다


def app_with(
    *,
    chat: Any = None,
    project_analysis: Any = None,
    turns: TurnRuns | None = None,
    origins: tuple[str, ...] = (SERVER_ORIGIN,),
) -> FastAPI:
    """라우트만 도는 앱입니다.

    서비스를 직접 꽂습니다. `ASGITransport`가 lifespan을 안 돌려서, 여는 자리에만
    맡기면 라우트가 빈 상태를 봅니다. 조립이 서비스를 어떻게 채우는지는 여기 관심이 아닙니다.
    """
    services = Services(
        chat=chat,
        project_analysis=project_analysis,
        callback_origins=TrustedOrigins.of(origins, TOKEN),
        turns=turns or TurnRuns(Stream(), entry_of, turn_timeout_seconds=60.0),
    )

    @asynccontextmanager
    async def open_services() -> AsyncGenerator[Services]:
        yield services

    app = create_app(open_services)
    setattr(app.state, STATE_KEY, services)
    return app


def settled(app: FastAPI) -> dict[str, list[Any]]:
    """httpx `event_hooks` 입니다. 응답을 받을 때마다 응답 뒤에 도는 분석이 끝나기를 기다립니다."""

    async def settle(response: Any) -> None:
        await getattr(app.state, STATE_KEY).analyses.drain()

    return {"response": [settle]}
