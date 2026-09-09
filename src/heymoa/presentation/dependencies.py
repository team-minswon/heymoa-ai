"""라우트가 의존을 받는 자리. `app.state`를 아는 곳은 여기뿐입니다.

라우트는 `Request`에서 값을 꺼내지 않습니다. 시그니처가 무엇에 의존하는지 말해야 라우트
하나만 보고 읽히고, 테스트가 갈아끼울 수 있습니다.
"""

from typing import Annotated

from fastapi import Depends, Request

from heymoa.application.policies.callback import TrustedOrigins
from heymoa.application.services.chat_message import ChatMessageService
from heymoa.application.services.meeting_execution import MeetingExecution
from heymoa.application.services.project_execution import ProjectExecution
from heymoa.application.services.transcript_analysis import TranscriptAnalysisService
from heymoa.application.services.turn_runs import TurnRuns
from heymoa.presentation.services import Services

__all__ = [
    "STATE_KEY",
    "AnalyzeDep",
    "ChatDep",
    "MeetingAnalysisDep",
    "ProjectAnalysisDep",
    "TrustedOriginsDep",
    "TurnRunsDep",
    "get_services",
]

STATE_KEY = "services"


async def get_services(request: Request) -> Services:
    services: Services = getattr(request.app.state, STATE_KEY)
    return services


ServicesDep = Annotated[Services, Depends(get_services)]


async def get_analyze(services: ServicesDep) -> TranscriptAnalysisService:
    return services.analyze


async def get_meeting_analysis(services: ServicesDep) -> MeetingExecution:
    return services.meeting_analysis


async def get_project_analysis(services: ServicesDep) -> ProjectExecution:
    return services.project_analysis


async def get_chat(services: ServicesDep) -> ChatMessageService:
    return services.chat


async def get_callback_origins(services: ServicesDep) -> TrustedOrigins:
    return services.callback_origins


async def get_turns(services: ServicesDep) -> TurnRuns:
    return services.turns


AnalyzeDep = Annotated[TranscriptAnalysisService, Depends(get_analyze)]
MeetingAnalysisDep = Annotated[MeetingExecution, Depends(get_meeting_analysis)]
ProjectAnalysisDep = Annotated[ProjectExecution, Depends(get_project_analysis)]
ChatDep = Annotated[ChatMessageService, Depends(get_chat)]
TrustedOriginsDep = Annotated[TrustedOrigins, Depends(get_callback_origins)]
TurnRunsDep = Annotated[TurnRuns, Depends(get_turns)]
