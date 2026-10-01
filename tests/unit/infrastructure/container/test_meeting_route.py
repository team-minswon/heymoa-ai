"""회의 Summary 경로가 관계 해석 스위치를 따라가는가. 고르는 것은 조립이라 조립을 실제로 지납니다."""

from typing import Any, cast

import httpx
import pytest

from heymoa.application.services.meeting_generation import AgendaRoute
from heymoa.infrastructure.config.settings import DatabaseSettings, RuntimeSettings
from heymoa.infrastructure.container.analysis_lanes import (
    build_analysis_running,
    build_meeting_analysis,
)
from heymoa.infrastructure.persistence.engine import create_engine
from heymoa.infrastructure.policies.loading import load_policies

POLICIES = load_policies()


def _route(runtime: RuntimeSettings) -> AgendaRoute:
    database = DatabaseSettings(DATABASE_URL="postgresql+psycopg://x:y@localhost:5432/z")
    execution = build_meeting_analysis(
        runtime,
        POLICIES,
        create_engine(database.url, database, POLICIES.database),
        httpx.AsyncClient(),
        cast(Any, None),
        cast(Any, None),
        list,
        build_analysis_running(POLICIES.database).meeting,
        cast(Any, None),
        cast(Any, None),
        cast(Any, None),
    )
    route: AgendaRoute = cast(Any, execution)._generation._generation._agendas
    return route


@pytest.mark.parametrize("relations", [True, False])
def test_관계_해석_스위치를_안건_경로에_싣습니다(relations: bool) -> None:
    route = _route(RuntimeSettings(MEETING_SUMMARY_RELATIONS_ENABLED=relations))
    assert route.with_relations is relations
