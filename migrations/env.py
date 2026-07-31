"""Alembic 환경.

**동기 엔진을 쓴다.** 마이그레이션은 배포 스텝에서 한 번 순차로 도는데 async가 주는 이득이 0이고,
비동기 템플릿은 greenlet 의존성을 끌어온다.

**자체 스키마만 관리한다.** LangGraph checkpointer는 자기 마이그레이션 시스템
(`checkpoint_migrations` 테이블)을 갖고 있어서 Alembic으로 감싸면 마이그레이션 시스템이 둘이 된다.
`include_object`가 checkpoint* 테이블을 배제하지 않으면 `--autogenerate`가 DROP TABLE을 제안한다.
checkpoint 테이블은 배포 파이프라인의 별도 스텝에서 `checkpointer.setup()`으로 만든다.

근거: docs/superpowers/specs/2026-07-21-heymoa-agent-foundation-design.md §3.11
"""

from logging.config import fileConfig
from typing import Any

from alembic import context
from sqlalchemy import create_engine, pool

from heymoa.infrastructure.config.settings import DatabaseSettings

config = context.config

# URL을 alembic config에 넣지 않는다. set_main_option은 ConfigParser를 거치는데
# BasicInterpolation이 %를 문법으로 읽어서, 생성된 비밀번호에 %가 들어간 URL
# (pa%40ss 같은 것)이 ValueError로 터진다. 여기서 config가 줄 게 없다 —
# alembic.ini에는 sqlalchemy.url 플레이스홀더 말고 sqlalchemy.* 옵션이 없다.
DATABASE_URL = DatabaseSettings().url

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# 자체 테이블이 아직 없다. 도메인 모델이 생기면 여기에 Base.metadata를 물린다.
target_metadata = None

CHECKPOINT_TABLES = (
    "checkpoints",
    "checkpoint_blobs",
    "checkpoint_writes",
    "checkpoint_migrations",
)


def include_object(
    obj: Any, name: str | None, type_: str, reflected: bool, compare_to: Any
) -> bool:
    """LangGraph 소유 테이블은 Alembic이 건드리지 않는다."""
    return not (type_ == "table" and name in CHECKPOINT_TABLES)


def run_migrations_offline() -> None:
    context.configure(
        url=DATABASE_URL,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_object=include_object,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = create_engine(DATABASE_URL, poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_object=include_object,
        )
        with context.begin_transaction():
            context.run_migrations()
    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
