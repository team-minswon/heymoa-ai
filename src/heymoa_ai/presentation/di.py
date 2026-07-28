"""구현을 정하는 곳. 실행 수단이나 저장소를 바꿀 때 고칠 파일은 여기 하나입니다."""

from collections.abc import Callable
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
    callback_factory: Callable[[], list[Any]] | None = None,
    deps: ChatDeps | None = None,
    approvals: Any = None,
) -> SendChatMessage:
    """`deps`가 없으면 도구 없이 돕니다 — APP-76까지의 구성입니다."""
    context_client = HttpContextClient(
        server_client, token=settings.internal_token.get_secret_value()
    )
    agent = LangGraphChatAgent(
        model, context_client, checkpointer, callback_factory, deps, approvals, settings
    )
    return SendChatMessage(agent)


def build_checkpoint_pool(settings: Settings) -> AsyncConnectionPool[Any]:
    """LangGraph checkpointer용 커넥션 풀입니다.

    **커넥션 하나로 쓰면 안 됩니다.** `AsyncPostgresSaver.from_conn_string`은 커넥션 하나를
    열고 재연결이 없어서, Postgres 재시작이나 idle timeout으로 한 번 끊기면 프로세스가
    살아 있는 내내 채팅이 죽습니다. 헬스체크는 정상이라 재기동도 안 걸립니다.
    풀은 끊긴 커넥션을 버리고 새로 뽑고, 덤으로 채팅끼리의 직렬화도 사라집니다.

    앞의 세 kwargs는 LangGraph가 요구하는 값입니다. `from_conn_string`이 쓰는 것과 같습니다.

    **풀만으로는 부족합니다.** 프로덕션에서 채팅이 통째로 멈춰 있었습니다. 앱은 커넥션을
    `ESTAB`으로 보는데 Postgres 쪽 `pg_stat_activity`에는 그 커넥션이 없었습니다.
    중간 장비가 유휴 흐름을 조용히 버려서 소켓이 한쪽만 살아 있는 상태였습니다.
    이 소켓에 checkpoint를 쓰면 ACK이 안 오고, TCP 재전송이 끝날 때까지(십수 분) 그냥
    멈춥니다. 예외도 타임아웃도 없어서 로그에 아무것도 안 남고 SSE는 keepalive만 흘립니다.

    그래서 세 가지를 겹칩니다. 하나만으로는 못 막습니다.

    - `keepalives*`: 유휴 중에 죽은 흐름을 60초 안에 알아냅니다
    - `tcp_user_timeout`: 이미 보낸 데이터가 ACK을 못 받을 때의 상한입니다.
      `Send-Q`에 쌓인 채 매달리던 그 경우를 끊는 것은 이 값뿐입니다
    - `check`: 꺼내주기 전에 확인하고, 죽었으면 버리고 새로 뽑습니다. 사용자는 못 느낍니다
    """
    return AsyncConnectionPool(
        psycopg_url(settings.database_url),
        open=False,
        # 죽은 커넥션을 사용자 요청에 물리지 않고 여기서 걸러냅니다.
        check=AsyncConnectionPool.check_connection,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
            "keepalives": 1,
            "keepalives_idle": 30,
            "keepalives_interval": 10,
            "keepalives_count": 3,
            # ms 단위입니다. 이 값이 없으면 `check`의 `SELECT 1`도 같이 매달립니다.
            "tcp_user_timeout": 10_000,
        },
    )
