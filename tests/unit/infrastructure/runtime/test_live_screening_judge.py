"""새 명제를 거르는 판정자가 `precision_judge` 를 따라가는가.

정밀 판정 모델이 켜져 있으면 Jev 는 새 명제를 거르지 않습니다. 둘이 같이 거르면 같은 명제를 두 번 버립니다.
"""

from dataclasses import replace
from typing import Any, cast

import httpx

from heymoa.infrastructure.config.settings import (
    DatabaseSettings,
    LlmSettings,
    ObservabilitySettings,
    RuntimeSettings,
    ServerSettings,
    StreamSettings,
)
from heymoa.infrastructure.connections.judge import build_judge_client
from heymoa.infrastructure.llm.decisions import JevDecisions
from heymoa.infrastructure.policies.loading import Policies, load_policies
from heymoa.infrastructure.runtime.config import Settings
from heymoa.infrastructure.runtime.lanes.live import live_dispatch
from tests.doubles.database import database_for, registry_for

_DATABASE = database_for("postgresql+psycopg://x:y@localhost:5432/z")

TOKEN = "not-a-secret"  # noqa: S105 — 조립만 지나가면 되는 자리 표시입니다
POLICIES = load_policies()


def _screening_judge(policies: Policies) -> object:
    settings = Settings(
        database=DatabaseSettings(DATABASE_URL="postgresql+psycopg://x:y@localhost:5432/z"),
        llm=LlmSettings(LLM_API_KEY="k"),
        server=ServerSettings(SERVER_BASE_URL="http://server:8080", INTERNAL_API_TOKEN=TOKEN),
        runtime=RuntimeSettings(),
        observability=ObservabilitySettings(),
        stream=StreamSettings(),
    )
    worker = live_dispatch(
        settings,
        policies,
        httpx.AsyncClient(),
        cast(Any, None),
        cast(Any, None),
        registry=registry_for(_DATABASE, cast(Any, None)),
        judge_client=build_judge_client(settings.llm, policies),
    )
    return cast(Any, worker)._service._note._executor._judge


def _with_source(source: str, *, enabled: bool = True) -> Policies:
    precision = POLICIES.live.precision_judge.model_copy(
        update={"judge_source": source, "enabled": enabled}
    )
    return replace(POLICIES, live=POLICIES.live.model_copy(update={"precision_judge": precision}))


def test_정밀_판정_모델이_켜져_있으면_Jev가_새_명제를_거르지_않습니다() -> None:
    assert _screening_judge(_with_source("model")) is None


def test_판정자가_Jev면_Jev가_새_명제를_거릅니다() -> None:
    assert isinstance(_screening_judge(_with_source("jev")), JevDecisions)


def test_정밀_판정이_꺼져_있으면_판정자가_model이어도_Jev가_새_명제를_거릅니다() -> None:
    assert isinstance(_screening_judge(_with_source("model", enabled=False)), JevDecisions)
