from typing import Any

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from heymoa.application.policies.runtime import DatabasePolicy
from heymoa.domain.value_objects.approval import ApprovalDecision
from heymoa.infrastructure.config.settings import DatabaseSettings
from heymoa.infrastructure.persistence.engine import connect_options, psycopg_url

__all__ = ["create_checkpoint_pool", "create_checkpointer"]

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
        },
    )


def create_checkpointer(pool: AsyncConnectionPool[Any]) -> AsyncPostgresSaver:
    """되읽을 타입을 허용 목록으로 못박은 checkpointer 입니다. 환경 변수나 LangGraph 기본값이
    엄격으로 바뀌어도 같게 돕니다."""
    serde = JsonPlusSerializer(allowed_msgpack_modules=_STATE_TYPES)
    return AsyncPostgresSaver(pool, serde=serde)
