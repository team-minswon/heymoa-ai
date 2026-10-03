"""관계 흐름이 heymoa-ai DB 원장에 쓰고, 다음 흐름이 그 원장을 읽어 이어 가는가 — 실제 Postgres.

판정자만 대역입니다. 두 흐름이 이어지려면 첫 흐름이 쓴 이력 길이를 다음 흐름이 DB 에서 읽어
그 자리부터 덧붙여야 합니다.
"""

from collections.abc import Iterator, Mapping, Sequence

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
from heymoa.infrastructure.persistence.live.relation_event_dao import RelationEventDao
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.database import database_for
from tests.doubles.live_progress import FakeLiveProgresses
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
        conn.execute(text("TRUNCATE relation_events"))
    engine.dispose()


@pytest.fixture
def ledger(schema: str) -> Iterator[RelationEventDao]:
    _truncate(schema)
    database = database_for(schema)
    yield RelationEventDao(database)
    database.engine.dispose()
    _truncate(schema)


@pytest.fixture
def flow(ledger: RelationEventDao) -> LangGraphRelationFlow:
    policies = load_policies()
    stage = RelationStage(
        ledger,
        FakeLiveProgresses(),
        _Implements(),
        policies.relations,
        SnapshotShortlistIndex(),
        policies.live.retrieval,
    )
    return LangGraphRelationFlow(stage, judge_seconds=5, ledger_seconds=5, max_concurrency=2)


async def test_끝점이_철회되면_DB_원장의_제안이_무효로_이어집니다(
    flow: LangGraphRelationFlow, ledger: RelationEventDao
) -> None:
    await flow.run_relations(_snapshot(), ())
    retract = ChangeDto(1, Operation.RETRACT, DECISION, None, None, ())
    await flow.run_relations(_snapshot(), (retract,))

    states = await ledger.find_states_by_note_id(NOTE)

    assert states[EDGE].status is RelationStatus.INVALID
