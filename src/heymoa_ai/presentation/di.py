"""구현을 정하는 곳. 실행 수단이나 저장소를 바꿀 때 고칠 파일은 여기 하나입니다."""

from typing import Any

import httpx

from heymoa_ai.application.use_cases.run_analysis import RunAnalysis
from heymoa_ai.application.use_cases.send_chat_message import SendChatMessage
from heymoa_ai.domain.ports.analysis import AnalysisResultStore, TranscriptAnalyzer
from heymoa_ai.infrastructure.chat.graph import LangGraphChatAgent
from heymoa_ai.infrastructure.config import Settings
from heymoa_ai.infrastructure.heymoa_server.context_client import HttpContextClient
from heymoa_ai.infrastructure.heymoa_server.notifier import HttpNotifier
from heymoa_ai.infrastructure.queue import InProcessQueue

__all__ = [
    "build_analysis_queue",
    "build_http_client",
    "build_send_chat_message",
    "build_server_client",
]


def build_http_client(
    settings: Settings, transport: httpx.AsyncBaseTransport | None = None
) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=settings.callback_timeout_seconds, transport=transport)


def build_analysis_queue(
    settings: Settings,
    analyzer: TranscriptAnalyzer,
    client: httpx.AsyncClient,
    results: AnalysisResultStore,
) -> InProcessQueue:
    use_case = RunAnalysis(analyzer=analyzer, results=results, notifier=HttpNotifier(client))
    return InProcessQueue(use_case, workers=settings.analysis_workers)


def build_server_client(
    settings: Settings, transport: httpx.AsyncBaseTransport | None = None
) -> httpx.AsyncClient:
    """heymoa-server 내부 조회 API 전용 클라이언트입니다.

    callback 클라이언트와 나누는 이유는 `base_url`입니다 — callback은 요청이 준 절대 URL로
    쏘고, 이쪽은 우리가 아는 상대 경로로 붙습니다.
    """
    return httpx.AsyncClient(
        base_url=settings.heymoa_server_base_url,
        timeout=settings.callback_timeout_seconds,
        transport=transport,
    )


def build_send_chat_message(
    settings: Settings,
    model: Any,
    server_client: httpx.AsyncClient,
    checkpointer: Any,
    callbacks: list[Any] | None = None,
) -> SendChatMessage:
    context_client = HttpContextClient(
        server_client, token=settings.internal_token.get_secret_value()
    )
    agent = LangGraphChatAgent(model, context_client, checkpointer, callbacks)
    return SendChatMessage(agent)
