"""관계 원장 스위치가 고르는 구현입니다. 기본은 heymoa-ai DB 의 작업 원장입니다."""

from typing import Any, cast

import httpx

from heymoa.infrastructure.config.settings import RuntimeSettings
from heymoa.infrastructure.container.live_lanes import relation_ledger
from heymoa.infrastructure.persistence.live.relation_event_dao import RelationEventDao
from heymoa.infrastructure.server.relation_ledger import HttpRelationLedger
from tests.doubles.database import registry_for


def test_기본_배포는_DB_원장에_씁니다() -> None:
    registry = registry_for(cast(Any, None), None)
    ledger = relation_ledger(RuntimeSettings(), httpx.AsyncClient(), registry)

    assert isinstance(ledger, RelationEventDao)


def test_server_로_바꾸면_server_이력에_씁니다() -> None:
    runtime = RuntimeSettings(RELATION_LEDGER="server")

    ledger = relation_ledger(runtime, httpx.AsyncClient(), cast(Any, None))

    assert isinstance(ledger, HttpRelationLedger)
