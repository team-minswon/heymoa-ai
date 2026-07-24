"""구현을 정하는 곳. 실행 수단이나 저장소를 바꿀 때 고칠 파일은 여기 하나입니다."""

from typing import Any

import httpx
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from heymoa_ai.application.use_cases.run_analysis import RunAnalysis
from heymoa_ai.application.use_cases.send_chat_message import SendChatMessage
from heymoa_ai.domain.ports.analysis import AnalysisResultStore, TranscriptAnalyzer
from heymoa_ai.infrastructure.chat.graph import LangGraphChatAgent
from heymoa_ai.infrastructure.chat.tools.types import ChatDeps
from heymoa_ai.infrastructure.config import Settings
from heymoa_ai.infrastructure.db import psycopg_url
from heymoa_ai.infrastructure.heymoa_server.context_client import HttpContextClient
from heymoa_ai.infrastructure.heymoa_server.notifier import HttpNotifier
from heymoa_ai.infrastructure.queue import InProcessQueue

__all__ = [
    "build_analysis_queue",
    "build_checkpoint_pool",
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
    notifier = HttpNotifier(
        client, settings.internal_token.get_secret_value(), settings.heymoa_server_base_url
    )
    use_case = RunAnalysis(analyzer=analyzer, results=results, notifier=notifier)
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
    deps: ChatDeps | None = None,
    approvals: Any = None,
) -> SendChatMessage:
    """`deps`가 없으면 도구 없이 돕니다 — APP-76까지의 구성입니다."""
    context_client = HttpContextClient(
        server_client, token=settings.internal_token.get_secret_value()
    )
    agent = LangGraphChatAgent(
        model, context_client, checkpointer, callbacks, deps, approvals, settings
    )
    return SendChatMessage(agent)


def build_checkpoint_pool(settings: Settings) -> AsyncConnectionPool[Any]:
    """LangGraph checkpointer용 커넥션 풀입니다.

    **커넥션 하나로 쓰면 안 됩니다.** `AsyncPostgresSaver.from_conn_string`은 커넥션 하나를
    열고 재연결이 없어서, Postgres 재시작이나 idle timeout으로 한 번 끊기면 프로세스가
    살아 있는 내내 채팅이 죽습니다. 헬스체크는 정상이라 재기동도 안 걸립니다.
    풀은 끊긴 커넥션을 버리고 새로 뽑고, 덤으로 채팅끼리의 직렬화도 사라집니다.

    세 kwargs는 LangGraph가 요구하는 값입니다 — `from_conn_string`이 쓰는 것과 같습니다.
    """
    return AsyncConnectionPool(
        psycopg_url(settings.database_url),
        open=False,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
    )
