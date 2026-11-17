"""uvicorn 이 불러가는 진입점입니다. 조립과 웹 표면을 엮습니다."""

from collections.abc import Callable

from fastapi import FastAPI

from heymoa.infrastructure import observability
from heymoa.infrastructure.observability.internal_auth import InternalAuthObserver
from heymoa.infrastructure.runtime import Runtime, Settings
from heymoa.infrastructure.runtime.lanes import Lane
from heymoa.presentation.app import create_app
from heymoa.presentation.app_state import AppState
from heymoa.presentation.internal_auth import InternalAuth

__all__ = ["app", "build"]


def build(settings: Settings | None = None) -> FastAPI:
    """설정대로 로그를 걸고 켜진 lane 으로 앱을 조립합니다.

    Args:
        settings: 없으면 환경 변수에서 읽습니다.
    """
    settings = settings or Settings.from_env()
    observability.configure(settings.observability.log_level, settings.observability.log_dir)
    lanes = _background_lanes(settings)
    if not settings.enables("chat"):
        return create_app(Runtime(settings, lanes=lanes).stages, None)
    from heymoa.infrastructure.runtime.lanes.chat import ChatLane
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
    """켜진 백그라운드 lane 만 불러와 만듭니다."""
    lanes: list[Lane] = []
    for name, load in _BACKGROUND.items():
        if settings.enables(name):
            lanes.append(load())
    return lanes


def _meeting_analysis() -> Lane:
    from heymoa.infrastructure.runtime.lanes.meeting_analysis import MeetingAnalysisLane
    from heymoa.presentation.schemas.meeting_analysis import meeting_analysis_request

    return MeetingAnalysisLane(meeting_analysis_request)


def _live() -> Lane:
    from heymoa.infrastructure.runtime.lanes.live import LiveLane

    return LiveLane()


def _deletion() -> Lane:
    from heymoa.infrastructure.runtime.lanes.deletion import DeletionLane

    return DeletionLane()


_BACKGROUND: dict[str, Callable[[], Lane]] = {
    "meeting_analysis": _meeting_analysis,
    "live": _live,
    "deletion": _deletion,
}

app = build()
