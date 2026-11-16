"""진입점. uvicorn 이 `heymoa.main:app` 을 import 합니다. 조립과 웹 표면을 엮기만 합니다."""

from collections.abc import Callable

from fastapi import FastAPI

from heymoa.infrastructure import observability
from heymoa.infrastructure.container import Runtime, Settings
from heymoa.infrastructure.container.lanes import Lane
from heymoa.infrastructure.observability.internal_auth import InternalAuthObserver
from heymoa.presentation.app import create_app
from heymoa.presentation.app_state import AppState
from heymoa.presentation.internal_auth import InternalAuth

__all__ = ["app", "build"]


def build(settings: Settings | None = None) -> FastAPI:
    """로그는 lifespan 보다 먼저 겁니다. 단계가 실패한 이유가 형식대로 남게 합니다."""
    settings = settings or Settings.from_env()
    observability.configure(settings.observability.log_level, settings.observability.log_dir)
    lanes = _background_lanes(settings)
    if not settings.enables("chat"):
        return create_app(Runtime(settings, lanes=lanes).stages, None)
    from heymoa.infrastructure.container.lanes.chat import ChatLane
    from heymoa.presentation.schemas.events import entry_of

    chat = ChatLane(entry_of)
    runtime = Runtime(settings, lanes=(chat, *lanes))
    auth = InternalAuth(
        settings.server.internal_token.get_secret_value(),
        settings.runtime.internal_auth_enforced,
        InternalAuthObserver().report_rejected,
    )

    def app_state() -> AppState:
        return AppState(
            chat=chat.service,
            turns=chat.turns,
            prompts=runtime.shared.prompt_versions,
            titles=chat.titles,
            internal_search=runtime.shared.internal_search,
            auth=auth,
        )

    return create_app(runtime.stages, app_state, lab_routes=settings.runtime.lab_routes_enabled)


def _background_lanes(settings: Settings) -> list[Lane]:
    """켜진 lane 의 모듈만 import 합니다. 꺼진 lane 의 그래프 · 프롬프트 · 어댑터는 프로세스에 안 올라옵니다."""
    lanes: list[Lane] = []
    for name, load in _BACKGROUND.items():
        if settings.enables(name):
            lanes.append(load())
    return lanes


def _meeting_analysis() -> Lane:
    from heymoa.infrastructure.container.lanes.meeting_analysis import MeetingAnalysisLane
    from heymoa.presentation.schemas.meeting_analysis import meeting_analysis_request

    return MeetingAnalysisLane(meeting_analysis_request)


def _live() -> Lane:
    from heymoa.infrastructure.container.lanes.live import LiveLane

    return LiveLane()


def _deletion() -> Lane:
    from heymoa.infrastructure.container.lanes.deletion import DeletionLane

    return DeletionLane()


_BACKGROUND: dict[str, Callable[[], Lane]] = {
    "meeting_analysis": _meeting_analysis,
    "live": _live,
    "deletion": _deletion,
}

app = build()
