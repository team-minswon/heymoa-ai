from typing import Any

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from heymoa.application.policies.runtime import DatabasePolicy
from heymoa.domain.value_objects.approval import ApprovalDecision
from heymoa.infrastructure.config.settings import DatabaseSettings
from heymoa.infrastructure.persistence.engine import connect_options, psycopg_url

__all__ = ["create_checkpoint_pool", "create_checkpointer", "setup_checkpoints"]

_STATE_TYPES = (ApprovalDecision,)
"""채팅 state 에 들어가는 우리 타입입니다. 메시지·`Interrupt` 는 LangGraph 가 이미 허용합니다.

여기 없는 타입은 되읽을 때 원래 값(문자열·dict)으로 떨어집니다. state 에 새 타입을 넣으면 여기 더합니다.
"""


def create_checkpoint_pool(
    url: str, settings: DatabaseSettings, budget: DatabasePolicy
) -> AsyncConnectionPool[Any]:
    """checkpoint 몫만큼 여는 풀입니다. `minimum_idle` 을 넘는 연결은 psycopg 기본 유휴 시간
    (10분) 뒤 닫습니다."""
    return AsyncConnectionPool(
        psycopg_url(url),
        open=False,
        min_size=min(budget.minimum_idle, budget.checkpoint_share),
        max_size=budget.checkpoint_share,
        max_lifetime=budget.max_lifetime_seconds,
        timeout=settings.checkpoint_pool_timeout_seconds,
        check=AsyncConnectionPool.check_connection,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
            **connect_options(settings),
            # 매달린 쿼리 하나가 풀 연결을 쥔 채 다른 채팅을 세우지 않게, DB 가 그 쿼리를 끊습니다.
            "options": f"-c statement_timeout={_milliseconds(budget.checkpoint_statement_timeout_seconds)}",
        },
    )


def _milliseconds(seconds: float) -> int:
    return max(1, round(seconds * 1000))


def create_checkpointer(pool: AsyncConnectionPool[Any]) -> AsyncPostgresSaver:
    """되읽을 타입을 허용 목록으로 못박은 checkpointer 입니다. 환경 변수나 LangGraph 기본값이
    엄격으로 바뀌어도 같게 돕니다."""
    serde = JsonPlusSerializer(allowed_msgpack_modules=_STATE_TYPES)
    return AsyncPostgresSaver(pool, serde=serde)


async def setup_checkpoints(url: str) -> None:
    """checkpoint 테이블을 만듭니다. 색인 생성이 풀의 쿼리 상한에 걸리지 않게 상한 없는 짧은 연결에서 돕니다."""
    async with AsyncPostgresSaver.from_conn_string(psycopg_url(url)) as saver:
        await saver.setup()
