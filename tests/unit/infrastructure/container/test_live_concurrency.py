"""lane 의 동시 실행 상한이 조립에서 어떻게 서는가.

실시간 cycle 은 겹침을 열린 시도 하나로 막아 연결을 쥐지 않으므로 상한이 연결 몫에 묶이지 않습니다.
분석은 아직 잠금이 연결을 쥐어 몫의 절반으로 자릅니다.
"""

import dataclasses
from typing import Any, cast

import httpx
import pytest

from heymoa.infrastructure.config.settings import (
    DatabaseSettings,
    LlmSettings,
    ObservabilitySettings,
    RuntimeSettings,
    ServerSettings,
    StreamSettings,
)
from heymoa.infrastructure.container.analysis_lanes import build_analysis_running
from heymoa.infrastructure.container.config import Settings
from heymoa.infrastructure.container.live_lanes import build_judge_client, live_dispatch
from heymoa.infrastructure.persistence.engine import create_engine
from heymoa.infrastructure.policies.loading import load_policies

TOKEN = "not-a-secret"  # noqa: S105 — 조립만 지나가면 되는 자리 표시입니다
POLICIES = load_policies()
LIVE_SHARE = POLICIES.database.live_share


def _limit(configured: int, live_share: int = LIVE_SHARE) -> int:
    """**조립을 실제로 지납니다.** helper 만 재면 조립에서 그것을 빼도 안 걸립니다."""
    settings = Settings(
        database=DatabaseSettings(DATABASE_URL="postgresql+psycopg://x:y@localhost:5432/z"),
        llm=LlmSettings(LLM_API_KEY="k"),
        server=ServerSettings(SERVER_BASE_URL="http://server:8080", INTERNAL_API_TOKEN=TOKEN),
        runtime=RuntimeSettings(),
        observability=ObservabilitySettings(),
        stream=StreamSettings(),
    )
    lane = POLICIES.lane.model_copy(update={"max_concurrency": configured})
    database = POLICIES.database.model_copy(update={"live_share": live_share})
    engine = create_engine(settings.database.url, settings.database, database)
    worker, _ = live_dispatch(
        settings,
        dataclasses.replace(POLICIES, lane=lane, database=database),
        engine,
        httpx.AsyncClient(),
        cast(Any, None),
        cast(Any, None),
        cast(Any, None),
        embeddings=cast(Any, None),
        judge_client=build_judge_client(settings, POLICIES),
        tracing=list,
    )
    return int(cast(Any, worker)._service._limiter.total_tokens)


def test_실시간_동시_실행은_연결_몫에_잘리지_않습니다() -> None:
    """cycle 이 연결을 쥐지 않으므로 상한은 게이트웨이 기준의 정책 값 그대로입니다."""
    assert _limit(LIVE_SHARE * 10) == LIVE_SHARE * 10


@pytest.mark.parametrize(
    ("share", "meeting", "project"),
    [(8, 2, 2), (6, 2, 1), (4, 1, 1), (2, 1, 1), (0, 1, 1)],
    ids=["넷에서_둘씩", "셋에서_회의_둘", "둘에서_하나씩", "하나면_각_하나", "몫이_없어도_각_하나"],
)
def test_분석_자리는_프로젝트가_절반을_내림해_갖고_회의가_나머지를_갖습니다(
    share: int, meeting: int, project: int
) -> None:
    """분석 하나가 상태 쓰기와 곁 색인으로 연결 둘까지 씁니다. 총 자리는 몫의 절반이고 합은 그대로입니다."""
    database = POLICIES.database.model_copy(update={"analysis_share": share})
    slots = build_analysis_running(database)

    assert (
        int(cast(Any, slots.meeting)._capacity.total_tokens),
        int(cast(Any, slots.project)._capacity.total_tokens),
    ) == (meeting, project)


def test_배포_정책은_회의와_프로젝트에_같은_수의_자리를_주고_몫이_예산_안에_남습니다() -> None:
    database = POLICIES.database
    slots = build_analysis_running(database)

    assert int(cast(Any, slots.meeting)._capacity.total_tokens) == int(
        cast(Any, slots.project)._capacity.total_tokens
    )
    assert (
        database.engine_connections + database.checkpoint_share <= database.max_connections_per_task
    )


def test_열린_시도의_회수_나이는_정책에서_옵니다() -> None:
    lane = POLICIES.lane.model_copy(update={"attempt_stale_seconds": 123.0})
    settings = Settings(
        database=DatabaseSettings(DATABASE_URL="postgresql+psycopg://x:y@localhost:5432/z"),
        llm=LlmSettings(LLM_API_KEY="k"),
        server=ServerSettings(SERVER_BASE_URL="http://server:8080", INTERNAL_API_TOKEN=TOKEN),
        runtime=RuntimeSettings(),
        observability=ObservabilitySettings(),
        stream=StreamSettings(),
    )
    policies = dataclasses.replace(POLICIES, lane=lane)
    engine = create_engine(settings.database.url, settings.database, policies.database)
    worker, _ = live_dispatch(
        settings,
        policies,
        engine,
        httpx.AsyncClient(),
        *(cast(Any, None),) * 3,
        embeddings=cast(Any, None),
        judge_client=build_judge_client(settings, POLICIES),
        tracing=list,
    )

    assert cast(Any, worker)._service._stale_after.total_seconds() == 123.0
