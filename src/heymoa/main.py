"""진입점. uvicorn이 `heymoa.main:app`을 import합니다.

조립과 웹 표면을 둘 다 아는 자리입니다. 층 안에 두지 않는 이유는, 진입점이 층이 아니라
층들을 엮는 자리이기 때문입니다. 여기 있어서 `presentation`이 조립을 모르게 둘 수 있습니다.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from heymoa.infrastructure import observability
from heymoa.infrastructure.container import Settings, container
from heymoa.presentation.app import create_app
from heymoa.presentation.services import Services

__all__ = ["app", "build"]


def build(settings: Settings | None = None) -> FastAPI:
    resolved = settings or Settings.from_env()
    # lifespan보다 먼저 걸어야 합니다. 그쪽은 uvicorn이 기동 로그를 찍은 뒤라, 조립이
    # 실패했을 때 그 이유가 형식 없이 나가거나 파일에 안 남습니다.
    observability.configure(resolved.observability.log_level, resolved.observability.log_dir)

    @asynccontextmanager
    async def open_services() -> AsyncGenerator[Services]:
        async with container(resolved) as assembled:
            yield Services(
                analyze=assembled.analyze,
                chat=assembled.chat,
                callback_origins=assembled.callback_origins,
                streaming=assembled.streaming,
            )

    return create_app(open_services)


app = build()
