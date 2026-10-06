"""관계 흐름이 서버 원장에 쓰고, 다음 흐름이 그 원장을 이어 읽어 잇는가 — 판정 기록은 실제 Postgres.

판정자와 서버만 대역입니다. 서버 대역은 원장 계약대로 순번을 매기고 `since` 뒤만 돌려줍니다.
"""

import json
from collections.abc import Iterator, Mapping, Sequence
from typing import Any

import httpx
import pytest
from sqlalchemy import create_engine, text

from heymoa.application.dto.live import LiveSnapshotDto, ProposalDto, UtteranceDto
from heymoa.application.dto.live.change import ChangeDto
from heymoa.application.dto.relations import RelationQueryDto
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.relations import RelationJudge
from heymoa.application.services.relations.stage import RelationStage
from heymoa.domain.value_objects.change import Operation
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.relation_lifecycle import RelationEdgeVo, RelationStatus
from heymoa.infrastructure.agent.live.relations.graph import LangGraphRelationFlow
from heymoa.infrastructure.persistence.live.relation_queue_dao import RelationQueueDao
from heymoa.infrastructure.persistence.live.statements import ensure_progress_statement
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.server.relation_ledger import HttpRelationLedger
from tests.doubles.database import database_for
from tests.doubles.ports import SnapshotShortlistIndex

NOTE = parse_tsid("0K9GVJT2C4Q2A")
DECISION = ProposalDto(
    Tsid(1), 1, ProposalKind.DECISION, "결제 모듈을 다음 스프린트에 넣습니다", False, 1, 1
)
ACTION = ProposalDto(
    Tsid(2), 1, ProposalKind.ACTION_ITEM, "민수가 결제 모듈을 옮깁니다", False, 1, 1
)
EDGE = RelationEdgeVo(ACTION.id.to_string(), DECISION.id.to_string(), "IMPLEMENTS")


class _Implements(RelationJudge):
    """어느 질문이든 첫 후보가 이행 관계라고 답합니다."""

    async def judge_relations(self, query: RelationQueryDto) -> Mapping[str, Sequence[int]]:
        return {"IMPLEMENTS": [1]}


class _LedgerServer:
    """덧붙인 사건에 순번을 매겨 담고, `since` 뒤의 사건을 돌려줍니다."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            since = int(request.url.params["since"])
            later = [event for event in self.events if event["sequence"] > since]
            return _ok({"events": later, "nextSince": None})
        results = []
        for event in json.loads(request.content)["events"]:
            self.events.append({**event, "sequence": len(self.events) + 1})
            results.append({"status": "APPLIED", "sequence": len(self.events), "reason": None})
        return _ok({"results": results})


def _ok(data: dict[str, Any]) -> httpx.Response:
    return httpx.Response(200, json={"success": True, "data": data, "error": None})


def _snapshot() -> LiveSnapshotDto:
    return LiveSnapshotDto(
        note_id=NOTE,
        meeting_ended=False,
        max_sequence=1,
        boundary_sequence=None,
        from_sequence=1,
        to_sequence=1,
        context_from_sequence=None,
        window=(),
        batch=(UtteranceDto(parse_tsid("0K9GVJT2C4Q2C"), 1, "민수가 옮기기로 했습니다", None),),
        proposals=(DECISION, ACTION),
    )


def _truncate(url: str) -> None:
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE live_context_progress CASCADE"))
    engine.dispose()


@pytest.fixture
def queue(schema: str) -> Iterator[RelationQueueDao]:
    _truncate(schema)
    database = database_for(schema)
    # 관계 흐름에 드는 회의는 분류 lane 이 진행 행을 먼저 세웁니다.
    with database.engine.begin() as conn:
        conn.execute(ensure_progress_statement(NOTE))
    yield RelationQueueDao(database)
    database.engine.dispose()
    _truncate(schema)


@pytest.fixture
def ledger() -> HttpRelationLedger:
    client = httpx.AsyncClient(transport=httpx.MockTransport(_LedgerServer()), base_url="http://s")
    return HttpRelationLedger(client, load_policies().relations)


@pytest.fixture
def flow(ledger: HttpRelationLedger, queue: RelationQueueDao) -> LangGraphRelationFlow:
    policies = load_policies()
    stage = RelationStage(
        ledger,
        queue,
        _Implements(),
        policies.relations,
        SnapshotShortlistIndex(),
        policies.live.retrieval,
    )
    return LangGraphRelationFlow(stage, judge_seconds=5, ledger_seconds=5, max_concurrency=2)


async def test_끝점이_철회되면_서버_원장의_제안이_무효로_이어집니다(
    flow: LangGraphRelationFlow, ledger: HttpRelationLedger
) -> None:
    await flow.run_relations(_snapshot(), ())
    retract = ChangeDto(1, Operation.RETRACT, DECISION, None, None, ())
    await flow.run_relations(_snapshot(), (retract,))

    states = await ledger.find_states_by_note_id(NOTE)

    assert states[EDGE].status is RelationStatus.INVALID


async def test_원장에_쓴_도착을_판정받은_것으로_DB에_남깁니다(
    flow: LangGraphRelationFlow, queue: RelationQueueDao
) -> None:
    await flow.run_relations(_snapshot(), ())
    judged = await queue.find_judged_by_note_id(NOTE)
    assert judged == frozenset({ACTION.id.to_string(), DECISION.id.to_string()})
