"""관계 원장 스위치가 고르는 구현입니다. 기본은 heymoa-ai DB 의 작업 원장입니다."""

from typing import Any, cast

import httpx

from heymoa.infrastructure.config.settings import RuntimeSettings
from heymoa.infrastructure.container.live_lanes import _relation_ledger
from heymoa.infrastructure.persistence.live.relation_ledger import PgRelationLedger
from heymoa.infrastructure.server.relation_ledger import HttpRelationLedger


def test_기본_배포는_DB_원장에_씁니다() -> None:
    ledger = _relation_ledger(RuntimeSettings(), httpx.AsyncClient(), cast(Any, None))

    assert isinstance(ledger, PgRelationLedger)


def test_server_로_바꾸면_server_이력에_씁니다() -> None:
    runtime = RuntimeSettings(RELATION_LEDGER="server")

    ledger = _relation_ledger(runtime, httpx.AsyncClient(), cast(Any, None))

    assert isinstance(ledger, HttpRelationLedger)
