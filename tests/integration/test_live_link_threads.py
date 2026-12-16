"""안건·관계 연결 thread 가 DB checkpoint 위에서 밀린 실행을 이어 돌리는지 봅니다(APP-924)."""

from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from heymoa.application.dto.agendas import (
    AgendaDto,
    ApplyStepDto,
    DueNoteDto,
    LinkRunDto,
    NoteAgendasDto,
    SettleStepDto,
)
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.interfaces.agendas import LinkStepError, NoteAgendasError
from heymoa.application.interfaces.relations import RelationLedgerError
from heymoa.application.services.live_link.agenda_link import AgendaLinkSteps
from heymoa.application.services.live_link.relation_link import RelationLinkDto, RelationLinkSteps
from heymoa.domain.value_objects.relations.lifecycle import RelationEdgeVo
from heymoa.infrastructure.agent.live.link.agenda_graph import build_agenda_graph
from heymoa.infrastructure.agent.live.link.relation_graph import build_relation_graph
from heymoa.infrastructure.agent.live.link.threads import LangGraphLinkThreads
from heymoa.infrastructure.persistence.agendas.records import AgendaSettleProgressRecord
from heymoa.infrastructure.persistence.checkpoints.checkpoint_saver import PgCheckpointSaver
from heymoa.infrastructure.persistence.checkpoints.link_fence import require_link_owner
from heymoa.infrastructure.persistence.database.engine import create_engine
from heymoa.infrastructure.persistence.database.transaction import SESSION
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner

pytestmark = pytest.mark.anyio

ANSWER = NoteAgendasDto(120, (AgendaDto(None, "a1", "예산", False, (new_tsid(),)),))


class _Reports:
    def report_wait(self, *_: Any) -> None: ...

    def report_hold(self, *_: Any) -> None: ...

    def report_error(self, *_: Any) -> None: ...


class _Steps(AgendaLinkSteps):
    def __init__(self, *, answer: NoteAgendasDto | None = ANSWER, held: bool = True) -> None:
        self.answer, self.held = answer, held
        self.settled = 0
        self.applied: list[NoteAgendasDto] = []
        self.advanced: list[int] = []
        self.fail_apply = 0
        self.fail_settle = 0
        self.notes: list[DueNoteDto] = []

    async def settle(self, note: DueNoteDto) -> SettleStepDto:
        self.notes.append(note)
        if self.fail_settle:
            self.fail_settle -= 1
            raise NoteAgendasError("일시 장애")
        self.settled += 1
        return SettleStepDto(self.answer)

    async def hold_claim(self, note_id: Tsid, owner: Tsid) -> bool:
        return self.held

    async def apply(self, note_id: Tsid, agendas: NoteAgendasDto) -> ApplyStepDto:
        if self.fail_apply:
            self.fail_apply -= 1
            raise NoteAgendasError("일시 장애")
        self.applied.append(agendas)
        return ApplyStepDto(applied=True)

    async def advance(self, note_id: Tsid, batches: int) -> None:
        self.advanced.append(batches)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def engine(checkpoint_db: str) -> Iterator[Engine]:
    engine = create_engine(checkpoint_db)
    yield engine
    engine.dispose()


class _ClaimingThreads(LangGraphLinkThreads):
    """운영처럼 담당을 잡은 뒤 돌립니다. checkpoint 쓰기는 지금 담당만 할 수 있습니다(`link_fence`)."""

    def __init__(self, engine: Engine, *graphs: Any) -> None:
        super().__init__(*graphs)
        self._engine = engine

    async def run_agendas(self, note: DueNoteDto, owner: Tsid) -> LinkRunDto:
        _claim(self._engine, note.note_id, owner)
        return await super().run_agendas(note, owner)

    async def run_relations(self, note: DueNoteDto, owner: Tsid) -> LinkRunDto:
        _claim(self._engine, note.note_id, owner)
        return await super().run_relations(note, owner)


def _claim(engine: Engine, note_id: Tsid, owner: Tsid) -> None:
    statement = insert(AgendaSettleProgressRecord).values(note_id=note_id, lease_owner=owner)
    with engine.begin() as connection:
        connection.execute(
            statement.on_conflict_do_update(index_elements=["note_id"], set_={"lease_owner": owner})
        )


def _threads(engine: Engine, steps: _Steps) -> LangGraphLinkThreads:
    saver = PgCheckpointSaver(TransactionRunner(engine, _Reports()))
    return _ClaimingThreads(engine, build_agenda_graph(steps, saver), None)


async def test_담당이_넘어간_뒤의_옛_실행은_checkpoint_를_남기지_못한다(engine: Engine) -> None:
    """끊긴 실행의 늦은 기록이 넘겨받은 쪽의 thread 를 덮지 않아야, 끊길 때 담당을 바로 놓을 수 있습니다."""
    saver = PgCheckpointSaver(TransactionRunner(engine, _Reports()))
    graph = build_agenda_graph(_Steps(), saver)
    note = DueNoteDto(new_tsid(), 8, 120)
    _claim(engine, note.note_id, new_tsid())
    with pytest.raises(LinkStepError):
        await LangGraphLinkThreads(graph, None).run_agendas(note, new_tsid())
    state = await graph.aget_state({"configurable": {"thread_id": f"{note.note_id}:agenda"}})
    assert state.values == {}


async def test_적용이_실패하면_다음_실행은_확정을_다시_부르지_않고_같은_결과로_적용한다(
    engine: Engine,
) -> None:
    steps = _Steps()
    steps.fail_apply = 1
    threads, note = _threads(engine, steps), DueNoteDto(new_tsid(), 8, 120)
    with pytest.raises(LinkStepError, match="^apply: NoteAgendasError$"):
        await threads.run_agendas(note, new_tsid())
    run = await threads.run_agendas(DueNoteDto(note.note_id, 12, 180), new_tsid())
    assert (run.resumed, steps.settled, steps.applied, steps.advanced) == (True, 1, [ANSWER], [8])


async def test_담당을_잃으면_적용도_커서_전진도_하지_않는다(engine: Engine) -> None:
    steps = _Steps(held=False)
    run = await _threads(engine, steps).run_agendas(DueNoteDto(new_tsid(), 8, 120), new_tsid())
    assert (run.applied, steps.applied, steps.advanced) == (False, [], [])


async def test_빈_확정이면_적용_없이_커서만_전진한다(engine: Engine) -> None:
    steps = _Steps(answer=None)
    run = await _threads(engine, steps).run_agendas(DueNoteDto(new_tsid(), 8, 120), new_tsid())
    assert (run.applied, steps.applied, steps.advanced) == (False, [], [8])


async def test_끝난_실행_뒤에는_새_구간을_연다(engine: Engine) -> None:
    steps = _Steps()
    threads, note_id = _threads(engine, steps), new_tsid()
    await threads.run_agendas(DueNoteDto(note_id, 8, 120), new_tsid())
    run = await threads.run_agendas(DueNoteDto(note_id, 16, 240), new_tsid())
    assert (run.resumed, steps.settled, steps.advanced) == (False, 2, [8, 16])


async def test_끝난_회의의_실행은_끝_마무리로_확정한다(engine: Engine) -> None:
    steps = _Steps()
    await _threads(engine, steps).run_agendas(
        DueNoteDto(new_tsid(), 8, 120, ended=True), new_tsid()
    )
    assert steps.notes[0].ended is True


async def test_끝_마무리의_확정이_끊긴_실행을_이어_돌려도_끝_마무리로_확정한다(
    engine: Engine,
) -> None:
    """이어 돌릴 때는 새 입력을 주지 않아, 끝났다는 사실이 상태에 남아 있어야 합니다."""
    steps = _Steps()
    steps.fail_settle = 1
    threads, note = _threads(engine, steps), DueNoteDto(new_tsid(), 8, 120, ended=True)
    with pytest.raises(LinkStepError):
        await threads.run_agendas(note, new_tsid())
    await threads.run_agendas(note, new_tsid())
    assert steps.notes[1].ended is True


async def test_끊긴_실행이_이미_끝_마무리였으면_이어_돈_뒤_다시_부르지_않는다(
    engine: Engine,
) -> None:
    """끝 마무리를 두 번 부르면 두 번째 답이 첫 결과를 덮거나, 두 번째 실패가 끝난 마무리를 다시 막습니다."""
    steps = _Steps()
    steps.fail_settle = 1
    threads, note = _threads(engine, steps), DueNoteDto(new_tsid(), 8, 120, ended=True)
    with pytest.raises(LinkStepError):
        await threads.run_agendas(note, new_tsid())
    await threads.run_agendas(note, new_tsid())
    assert len(steps.notes) == 2


async def test_회의_중에_밀린_실행이_있는_채로_회의가_끝나면_이어_돈_뒤_끝_마무리까지_한다(
    engine: Engine,
) -> None:
    """이어 돈 실행은 옛 구간의 회의 중 확정입니다. 서비스가 이 tick 뒤 thread 를 지우므로 여기서 끝 마무리를 놓치면
    다시 오지 않습니다."""
    steps = _Steps()
    steps.fail_settle = 1
    threads, note_id = _threads(engine, steps), new_tsid()
    with pytest.raises(LinkStepError):
        await threads.run_agendas(DueNoteDto(note_id, 8, 120), new_tsid())
    await threads.run_agendas(DueNoteDto(note_id, 12, 180, ended=True), new_tsid())
    assert [(n.ended, n.processed_batches) for n in steps.notes] == [
        (False, 8),
        (False, 8),
        (True, 12),
    ]


class _RelationSteps(RelationLinkSteps):
    def __init__(self, link: RelationLinkDto) -> None:
        self.link_answer = link
        self.linked = 0
        self.keys: list[Tsid] = []
        self.advanced: list[int] = []
        self.fail_apply = 0

    async def link(self, note: DueNoteDto) -> RelationLinkDto:
        self.linked += 1
        return self.link_answer

    async def hold_claim(self, note_id: Tsid, owner: Tsid) -> bool:
        return True

    async def apply(self, note: DueNoteDto, link: RelationLinkDto, cycle_key: Tsid) -> ApplyStepDto:
        self.keys.append(cycle_key)
        if self.fail_apply:
            self.fail_apply -= 1
            raise RelationLedgerError("일시 장애")
        return ApplyStepDto(applied=True)

    async def advance(
        self, note_id: Tsid, batches: int, link: RelationLinkDto, cycle_key: Tsid
    ) -> None:
        self.advanced.append(batches)


EDGE = RelationLinkDto(
    (new_tsid(),), (RelationEdgeVo(str(new_tsid()), str(new_tsid()), "CHALLENGES"),), ()
)


def _relation_threads(engine: Engine, steps: _RelationSteps) -> LangGraphLinkThreads:
    saver = PgCheckpointSaver(TransactionRunner(engine, _Reports()))
    return _ClaimingThreads(
        engine, build_agenda_graph(_Steps(), saver), build_relation_graph(steps, saver)
    )


async def test_관계_적용을_이어_돌리면_같은_cycle_key_로_다시_쓴다(engine: Engine) -> None:
    steps = _RelationSteps(EDGE)
    steps.fail_apply = 1
    threads, note = _relation_threads(engine, steps), DueNoteDto(new_tsid(), 8, 120)
    with pytest.raises(LinkStepError, match="^apply: RelationLedgerError$"):
        await threads.run_relations(note, new_tsid())
    await threads.run_relations(note, new_tsid())
    assert (steps.linked, len(set(steps.keys)), steps.advanced) == (1, 1, [8])


async def test_끝_마무리의_관계_적용을_이어_돌린_뒤_새_구간을_다시_열지_않는다(
    engine: Engine,
) -> None:
    """이미 마무리한 뒤 새 구간을 열면 그 추가 읽기의 실패가 끝난 회의의 닫기를 다시 막습니다."""
    steps = _RelationSteps(EDGE)
    steps.fail_apply = 1
    threads, note = _relation_threads(engine, steps), DueNoteDto(new_tsid(), 8, 120, ended=True)
    with pytest.raises(LinkStepError):
        await threads.run_relations(note, new_tsid())
    await threads.run_relations(note, new_tsid())
    assert steps.linked == 1


async def test_쓸_것이_없으면_적용_없이_커서만_전진한다(engine: Engine) -> None:
    steps = _RelationSteps(RelationLinkDto((new_tsid(),), (), ()))
    run = await _relation_threads(engine, steps).run_relations(
        DueNoteDto(new_tsid(), 8, 120), new_tsid()
    )
    assert (run.applied, steps.keys, steps.advanced) == (False, [], [8])


async def test_thread_를_지우면_밀린_실행도_사라진다(engine: Engine) -> None:
    steps = _RelationSteps(EDGE)
    steps.fail_apply = 1
    threads, note = _relation_threads(engine, steps), DueNoteDto(new_tsid(), 8, 120)
    with pytest.raises(LinkStepError, match="^apply: RelationLedgerError$"):
        await threads.run_relations(note, new_tsid())
    await threads.delete_threads(note.note_id)
    run = await threads.run_relations(note, new_tsid())
    assert (run.resumed, steps.linked) == (False, 2)


async def test_담당을_잃으면_결과에_담당_잃음이_실린다(engine: Engine) -> None:
    """정상 종료로 보이면 끝난 회의를 닫아 넘겨받은 쪽의 thread 를 지웁니다."""
    run = await _threads(engine, _Steps(held=False)).run_agendas(
        DueNoteDto(new_tsid(), 8, 120), new_tsid()
    )
    assert run.lost_claim is True


def test_담당_확인을_마친_쓰기가_커밋하기_전에는_다른_태스크가_담당을_잡지_못한다(
    engine: Engine,
) -> None:
    """확인과 커밋 사이에 담당이 넘어가면, 확인을 통과한 옛 쓰기가 넘겨받은 쪽의 thread 를 덮습니다."""
    note_id, old = new_tsid(), new_tsid()
    _claim(engine, note_id, old)
    with Session(engine) as session, session.begin():
        token = SESSION.set(session)
        try:
            require_link_owner({"thread_id": f"{note_id}:agenda", "owner": str(old)})
        finally:
            SESSION.reset(token)
        with engine.connect() as other:
            other.execute(text("SET lock_timeout = '200ms'"))
            with pytest.raises(OperationalError):
                other.execute(
                    text(
                        "UPDATE agenda_settle_progress SET lease_owner = NULL WHERE note_id = :id"
                    ),
                    {"id": str(note_id)},
                )
