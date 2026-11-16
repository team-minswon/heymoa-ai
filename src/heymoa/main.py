"""진입점. uvicorn이 `heymoa.main:app`을 import합니다.

조립과 웹 표면을 둘 다 아는 자리입니다. 층 안에 두지 않는 이유는, 진입점이 층이 아니라
층들을 엮는 자리이기 때문입니다. 여기 있어서 `presentation`이 조립을 모르게 둘 수 있습니다.
"""

from fastapi import FastAPI

from heymoa.infrastructure import observability
from heymoa.infrastructure.container import Runtime, Settings
from heymoa.infrastructure.observability.internal_auth import InternalAuthObserver
from heymoa.presentation.app import create_app
from heymoa.presentation.internal_auth import InternalAuth
from heymoa.presentation.schemas.events import entry_of
from heymoa.presentation.schemas.meeting_analysis import meeting_analysis_request
from heymoa.presentation.services import Services

__all__ = ["app", "build"]


def build(settings: Settings | None = None) -> FastAPI:
    """설정을 읽고 로그를 건 뒤, 실행기의 단계를 웹 앱에 얹습니다.

    로그는 lifespan보다 먼저 겁니다. lifespan은 uvicorn이 기동 로그를 찍은 뒤라, 단계가
    실패했을 때 그 이유가 형식 없이 나가거나 파일에 안 남습니다.
    """
    resolved = settings or Settings.from_env()
    observability.configure(resolved.observability.log_level, resolved.observability.log_dir)
    runtime = Runtime(resolved, turn_entry=entry_of, meeting_request=meeting_analysis_request)
    auth = InternalAuth(
        resolved.server.internal_token.get_secret_value(),
        resolved.runtime.internal_auth_enforced,
        InternalAuthObserver().report_rejected,
    )
    return create_app(
        runtime.stages,
        lambda: _services(runtime, auth),
        lab_routes=resolved.runtime.lab_routes_enabled,
    )


def _services(runtime: Runtime, auth: InternalAuth) -> Services:
    assembly = runtime.assembly
    return Services(
        chat=assembly.chat,
        turns=runtime.turns,
        prompts=assembly.prompts,
        titles=assembly.chat_titles,
        internal_search=assembly.internal_search,
        auth=auth,
    )


app = build()
