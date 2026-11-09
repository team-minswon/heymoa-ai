"""진입점. uvicorn이 `heymoa.main:app`을 import합니다.

조립과 웹 표면을 둘 다 아는 자리입니다. 층 안에 두지 않는 이유는, 진입점이 층이 아니라
층들을 엮는 자리이기 때문입니다. 여기 있어서 `presentation`이 조립을 모르게 둘 수 있습니다.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from heymoa.application.services.chat.turn_run_service import TurnRunService
from heymoa.infrastructure import observability
from heymoa.infrastructure.container import Settings, container
from heymoa.infrastructure.observability.chat_turns import ChatTurnObserver
from heymoa.infrastructure.observability.internal_auth import InternalAuthObserver
from heymoa.presentation.app import create_app
from heymoa.presentation.internal_auth import InternalAuth
from heymoa.presentation.schemas.events import entry_of
from heymoa.presentation.schemas.meeting_analysis import meeting_analysis_request
from heymoa.presentation.services import Services

__all__ = ["app", "build"]


def build(settings: Settings | None = None) -> FastAPI:
    resolved = settings or Settings.from_env()
    # lifespan보다 먼저 걸어야 합니다. 그쪽은 uvicorn이 기동 로그를 찍은 뒤라, 조립이
    # 실패했을 때 그 이유가 형식 없이 나가거나 파일에 안 남습니다.
    observability.configure(resolved.observability.log_level, resolved.observability.log_dir)

    @asynccontextmanager
    async def open_services() -> AsyncGenerator[Services]:
        async with container(
            resolved,
            meeting_request=meeting_analysis_request,
        ) as assembled:
            yield Services(
                chat=assembled.chat,
                # 변환기는 하나입니다. 스트림 엔트리의 `data` 가 web 이 받는 wire 스키마와
                # 같아야 하고, application 은 presentation 을 import 할 수 없어서 여기서 잇습니다.
                turns=TurnRunService(
                    assembled.turn_stream,
                    entry_of,
                    turn_timeout_seconds=assembled.turn_timeout_seconds,
                    sweep_seconds=resolved.stream.cancel_sweep_seconds,
                    capacity=assembled.chat_admission.max_running_turns,
                    admission_wait=assembled.chat_admission.wait_seconds,
                    retry_after=assembled.chat_admission.retry_after_seconds,
                    drain_seconds=assembled.chat_drain.seconds,
                    drain_settle_seconds=assembled.chat_drain.settle_seconds,
                    observer=ChatTurnObserver(),
                    heartbeat=assembled.turn_heartbeat,
                    english_failures=assembled.english_failures,
                ),
                prompts=assembled.prompts,
                titles=assembled.chat_titles,
                internal_search=assembled.internal_search,
                auth=InternalAuth(
                    resolved.server.internal_token.get_secret_value(),
                    resolved.runtime.internal_auth_enforced,
                    InternalAuthObserver().report_rejected,
                ),
                stop_intake=assembled.stop_intake,
            )

    return create_app(open_services, lab_routes=resolved.runtime.lab_routes_enabled)


app = build()
