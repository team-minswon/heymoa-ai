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
from sqlalchemy import engine_from_config, pool

from heymoa_ai.infrastructure.config import Settings

config = context.config
config.set_main_option("sqlalchemy.url", Settings.from_env().database_url)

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
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_object=include_object,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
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
