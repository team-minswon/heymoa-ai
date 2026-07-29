"""분석 라우트가 의존을 받는 자리.

**라우트는 `Request`에서 값을 꺼내지 않습니다.** 시그니처가 무엇에 의존하는지 말해야
읽는 사람이 라우트 하나만 보고 알 수 있고, 테스트가 `app.dependency_overrides`로
갈아끼울 수 있습니다.

**슬라이스마다 따로 두는 이유**는 공용 deps 하나를 두면 그것이 두 슬라이스를 다 import해서,
채팅 라우트가 분석을 아는 경로가 생기기 때문입니다. `lint-imports`가 그것을 막습니다.
"""

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request

from heymoa_ai.analysis.application.ports import AnalysisQueue
from heymoa_ai.platform.config.settings import ServerSettings

__all__ = ["AnalysisServices", "QueueDep", "ServerSettingsDep", "get_services"]

STATE_KEY = "analysis_services"


@dataclass(frozen=True, slots=True)
class AnalysisServices:
    """앱 수명 동안 하나입니다. 자원(엔진·클라이언트)은 여기 안 담습니다."""

    server: ServerSettings
    """라우트가 설정에서 보는 것은 heymoa-server 연동값뿐입니다."""
    queue: AnalysisQueue


def get_services(request: Request) -> AnalysisServices:
    """`lifespan`이 담아둔 것을 꺼냅니다. **여기가 `app.state`를 아는 유일한 곳입니다.**"""
    services: AnalysisServices = getattr(request.app.state, STATE_KEY)
    return services


ServicesDep = Annotated[AnalysisServices, Depends(get_services)]


def get_queue(services: ServicesDep) -> AnalysisQueue:
    return services.queue


def get_server_settings(services: ServicesDep) -> ServerSettings:
    return services.server


QueueDep = Annotated[AnalysisQueue, Depends(get_queue)]
ServerSettingsDep = Annotated[ServerSettings, Depends(get_server_settings)]
