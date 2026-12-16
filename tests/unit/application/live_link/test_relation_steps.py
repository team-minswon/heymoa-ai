"""관계 thread 의 걸음: 다시 할 실패만 올리고, 원장에는 쓸 사건이 있을 때만 한 요청으로 씁니다."""

from collections.abc import Sequence

import pytest

from heymoa.application.dto.agendas import DueNoteDto, NoteAgendasDto
from heymoa.application.dto.live import LiveSnapshotDto, ProposalDto, UtteranceDto
from heymoa.application.dto.live.dispatch import AttemptDto
from heymoa.application.dto.live.segments import SegmentPageDto
from heymoa.application.dto.relations import (
    EndpointChangeDto,
    RelateAnswerDto,
    RelateRequestDto,
)
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.interfaces.agendas import LinkQueue, NoteAgendasError
from heymoa.application.interfaces.live.errors import LiveRetryableError
from heymoa.application.interfaces.relations import (
    RelationLedgerAuthError,
    RelationLedgerError,
    RelationLedgerRejectedError,
    RelationProgress,
)
from heymoa.application.interfaces.storage import StorageTimeoutError, StorageUnavailableError
from heymoa.application.services.agendas.live_inputs import TranscriptTexts
from heymoa.application.services.live_link.relation_link import RelationLinkDto, RelationLinkSteps
from heymoa.application.services.relations.lifecycle import (
    RelationContext,
    decide_relation,
    propose_relation,
)
from heymoa.domain.value_objects.language import Language
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.relations.lifecycle import (
    EndpointChange,
    RelationEdgeVo,
    RelationEventType,
    RelationEventVo,
)
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.live_context import FakeLiveRuns, FakeLiveSource
from tests.doubles.ports import SnapshotShortlistIndex
from tests.doubles.relations import FakeRelationLedger

POLICIES = load_policies()
RELATIONS = POLICIES.relations
BY_LANGUAGE = {language: load_policies(language=language).relations for language in Language}
NOTE = new_tsid()
DUE = DueNoteDto(NOTE, 8, 2)
KEY = new_tsid()
DECISION = ProposalDto(new_tsid(), 1, ProposalKind.DECISION, "공급사를 바꾼다", False, 2, 2)
REASON = ProposalDto(new_tsid(), 1, ProposalKind.INSIGHT, "단가가 낮다", False, 1, 1)
OTHER_DECISION = ProposalDto(new_tsid(), 1, ProposalKind.DECISION, "예산을 줄인다", False, 1, 1)
OTHER_REASON = ProposalDto(new_tsid(), 1, ProposalKind.ISSUE, "견적이 늦다", False, 1, 1)
OPEN = (DECISION, REASON, OTHER_DECISION, OTHER_REASON)
EDGE = RelationEdgeVo(str(REASON.id), str(DECISION.id), "SUPPORTS")
SUPPORTS = RelationEdgeVo(str(REASON.id), str(DECISION.id), "SUPPORTS")
OLD = RelationEdgeVo(str(OTHER_REASON.id), str(OTHER_DECISION.id), "SUPPORTS")


def _snapshot(proposals: Sequence[ProposalDto]) -> LiveSnapshotDto:
    return LiveSnapshotDto(
        note_id=NOTE,
        meeting_ended=False,
        max_sequence=2,
        boundary_sequence=None,
        from_sequence=2,
        to_sequence=2,
        context_from_sequence=None,
        window=(),
        batch=(UtteranceDto(new_tsid(), 2, "발화 2", None),),
        proposals=tuple(proposals),
    )


def _history(*edges: RelationEdgeVo) -> list[RelationEventVo]:
    """`결정의 이유` 로 제안된 열린 관계들입니다."""
    context = RelationContext({}, {str(p.id): p.kind for p in OPEN}, {str(p.id): 1 for p in OPEN})
    return [e for edge in edges for e in propose_relation(context, edge, "결정의 이유", RELATIONS)]


class _Agendas:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error

    async def load_agendas(self, note_id: Tsid) -> NoteAgendasDto:
        if self.error is not None:
            raise self.error
        return NoteAgendasDto(None, ())

    async def save_agendas(self, note_id: Tsid, agendas: NoteAgendasDto) -> NoteAgendasDto:
        return agendas


class _Linker:
    def __init__(self, answer: RelateAnswerDto | None = None, error: Exception | None = None):
        self.answer, self.error = answer, error
        self.requests: list[RelateRequestDto] = []

    async def link_relations(
        self, request: RelateRequestDto, run_key: str
    ) -> RelateAnswerDto | None:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        return self.answer


class _Progress(RelationProgress):
    def __init__(
        self, linked: Sequence[Tsid] = (), changes: Sequence[EndpointChangeDto] = ()
    ) -> None:
        self.linked = {str(p) for p in linked}
        self.changes = list(changes)
        self.relation_batches = 0
        self.advance_key: Tsid | None = None
        self.ready: set[str] | None = None
        """색인·임베딩을 마친 명제입니다. None 이면 열린 명제 전부입니다."""

    async def find_linked_proposals(self, note_id: Tsid) -> frozenset[str]:
        return frozenset(self.linked)

    async def find_ready_proposals(self, note_id: Tsid) -> frozenset[str]:
        return (
            frozenset(self.ready) if self.ready is not None else frozenset(str(p.id) for p in OPEN)
        )

    async def save_endpoint_changes(
        self, attempt: AttemptDto, changes: Sequence[EndpointChangeDto]
    ) -> None:
        self.changes += changes

    async def find_endpoint_changes(self, note_id: Tsid) -> tuple[EndpointChangeDto, ...]:
        return tuple(self.changes)

    async def record_relation_advance(
        self,
        note_id: Tsid,
        advance_key: Tsid,
        batches: int,
        proposal_ids: Sequence[str],
        change_count: int,
    ) -> None:
        if advance_key == self.advance_key:
            return
        self.advance_key = advance_key
        self.relation_batches = max(self.relation_batches, batches)
        self.linked |= set(proposal_ids)
        del self.changes[:change_count]


class _Queue(LinkQueue):
    async def find_due_notes(
        self, agenda_every: int, relation_every: int | None, limit: int
    ) -> tuple[DueNoteDto, ...]:
        return ()

    async def claim(self, note_id: Tsid, owner: Tsid, seconds: float) -> bool:
        return True

    async def extend_claim(self, note_id: Tsid, owner: Tsid, seconds: float) -> bool:
        return True

    async def unclaim(self, note_id: Tsid, owner: Tsid) -> None: ...

    async def mark_settled_batches(self, note_id: Tsid, batches: int) -> None: ...

    async def mark_closed(self, note_id: Tsid) -> None: ...


class _BrokenLedger(FakeRelationLedger):
    def __init__(self, error: Exception) -> None:
        super().__init__()
        self.error = error

    async def save_all(
        self,
        note_id: Tsid,
        cycle_key: Tsid,
        events: Sequence[RelationEventVo],
        language: Language,
    ) -> tuple[str | None, ...]:
        raise self.error


def _steps(  # noqa: PLR0913 — 걸음이 읽는 정본마다 대역 하나입니다
    *,
    proposals: Sequence[ProposalDto] = (DECISION, REASON),
    linker: _Linker | None = None,
    progress: _Progress | None = None,
    ledger: FakeRelationLedger | None = None,
    agendas: _Agendas | None = None,
    queue: _Queue | None = None,
) -> RelationLinkSteps:
    source = FakeLiveSource(pages={NOTE: SegmentPageDto(NOTE, False, None, ())})
    return RelationLinkSteps(
        FakeLiveRuns(_snapshot(proposals)),
        TranscriptTexts(source),
        SnapshotShortlistIndex(),
        agendas or _Agendas(),
        linker or _Linker(),
        progress or _Progress(),
        ledger or FakeRelationLedger(),
        queue or _Queue(),
        POLICIES.agendas,
        BY_LANGUAGE,
    )


FOR = RelateAnswerDto((SUPPORTS,))


async def test_후보가_없으면_관계를_묻지_않고_새_명제를_본_것으로_남긴다() -> None:
    """결정이 없는 구간은 「결정의 이유」가 설 수 없어 과금되는 호출을 하지 않습니다."""
    linker = _Linker(FOR)
    link = await _steps(proposals=(REASON,), linker=linker).link(DUE)
    assert (link.new, linker.requests) == ((REASON.id,), [])


async def test_사실과_문제_사이도_관계를_묻는다() -> None:
    linker = _Linker(FOR)
    await _steps(proposals=(REASON, OTHER_REASON), linker=linker).link(DUE)
    assert linker.requests[0].candidates


async def test_못_읽은_답이면_간선_없이_새_명제를_본_것으로_남긴다() -> None:
    """본 것으로 남기지 않으면 같은 명제를 다음 구간마다 다시 묻습니다."""
    link = await _steps(linker=_Linker(None)).link(DUE)
    assert (set(link.new), link.edges) == ({DECISION.id, REASON.id}, ())


@pytest.mark.parametrize(
    "error",
    [
        NoteAgendasError("안건 읽기 실패"),
        RelationLedgerError("원장 장애"),
        StorageUnavailableError("DB"),
        StorageTimeoutError("DB 시간 초과"),
        LiveRetryableError("server 장애"),
    ],
    ids=type,
)
async def test_다시_하면_달라질_실패는_올린다(error: Exception) -> None:
    """올려야 thread 가 밀린 채 남고 담당 만료 뒤 같은 구간을 다시 합니다."""
    with pytest.raises(type(error)):
        await _steps(linker=_Linker(error=error)).link(DUE)


async def test_관계_호출이_실패해도_쌓인_끝점_변화에는_반응한다() -> None:
    progress = _Progress(
        changes=[
            EndpointChangeDto(
                str(OTHER_REASON.id), EndpointChange.CORRECT, ProposalKind.DECISION, 1
            )
        ]
    )
    link = await _steps(linker=_Linker(error=RuntimeError("모델")), progress=progress).link(DUE)
    assert link.changes == (
        EndpointChangeDto(str(OTHER_REASON.id), EndpointChange.CORRECT, ProposalKind.DECISION, 1),
    )


async def test_쓸_사건이_없으면_원장을_부르지_않는다() -> None:
    """빈 덧붙이기는 server 가 거절합니다."""
    ledger = FakeRelationLedger()
    await _steps(ledger=ledger).apply(DUE, RelationLinkDto((DECISION.id,), (), ()), KEY)
    assert ledger.cycle_keys == []


async def test_끝점_변화_반응과_새_간선을_한_요청에_쓴다() -> None:
    ledger = FakeRelationLedger(_history(OLD))
    link = RelationLinkDto(
        (DECISION.id,),
        (EDGE,),
        (
            EndpointChangeDto(
                str(OTHER_REASON.id), EndpointChange.CORRECT, ProposalKind.DECISION, 1
            ),
        ),
    )
    await _steps(proposals=OPEN, ledger=ledger).apply(DUE, link, KEY)
    written = [(e.type, e.edge) for e in ledger.events[1:]]
    assert (ledger.cycle_keys, written) == (
        [KEY],
        [(RelationEventType.FLAGGED, OLD), (RelationEventType.ASSERTED, SUPPORTS)],
    )


async def test_사람이_기각한_근거로는_다시_제안하지_않는다() -> None:
    proposed = _history(SUPPORTS)
    context = RelationContext({}, {}, {str(REASON.id): 1, str(DECISION.id): 1})
    rejected = decide_relation(context.with_events(proposed), SUPPORTS, approve=False)
    ledger = FakeRelationLedger([*proposed, rejected])
    await _steps(ledger=ledger).apply(DUE, RelationLinkDto((DECISION.id,), (EDGE,), ()), KEY)
    assert ledger.cycle_keys == []


async def test_정책이_받지_않는_종류_쌍은_그_간선만_건너뛴다() -> None:
    """결정 → 이유 방향은 SUPPORTS 의 끝점 표에 없습니다. 이 간선 하나 때문에 나머지를 버리지 않습니다."""
    ledger = FakeRelationLedger()
    backwards = RelationEdgeVo(str(DECISION.id), str(REASON.id), "SUPPORTS")
    link = RelationLinkDto((DECISION.id,), (backwards, EDGE), ())
    await _steps(ledger=ledger).apply(DUE, link, KEY)
    assert [e.edge for e in ledger.events] == [SUPPORTS]


async def test_지금_판에_없는_끝점의_간선은_그것만_건너뛴다() -> None:
    """그사이 닫힌 명제는 스냅숏에 없어 판을 모릅니다."""
    ledger = FakeRelationLedger()
    gone = RelationEdgeVo(str(new_tsid()), str(DECISION.id), "SUPPORTS")
    link = RelationLinkDto((DECISION.id,), (gone, EDGE), ())
    await _steps(ledger=ledger).apply(DUE, link, KEY)
    assert [e.edge for e in ledger.events] == [SUPPORTS]


async def test_원장이_거절하면_소비하고_거짓이다() -> None:
    """거절은 원장 오류의 하위라 따로 가리지 않으면 같은 구간을 끝없이 다시 씁니다."""
    ledger = _BrokenLedger(RelationLedgerRejectedError("거절"))
    step = await _steps(ledger=ledger).apply(DUE, RelationLinkDto((), (EDGE,), ()), KEY)
    assert (step.applied, step.consumed) == (False, "RelationLedgerRejectedError")


async def test_원장_장애는_올린다() -> None:
    """올려야 같은 cycle_key 로 이어 써서 사건이 한 번만 남습니다."""
    ledger = _BrokenLedger(RelationLedgerError("장애"))
    with pytest.raises(RelationLedgerError):
        await _steps(ledger=ledger).apply(DUE, RelationLinkDto((), (EDGE,), ()), KEY)


async def test_이미_쓴_반응은_다시_쓰지_않는다() -> None:
    """같은 구간을 다시 적용해도 이력에 있는 반응을 또 덧붙이지 않습니다."""
    ledger = FakeRelationLedger(_history(OLD))
    link = RelationLinkDto(
        (),
        (),
        (
            EndpointChangeDto(
                str(OTHER_REASON.id), EndpointChange.CORRECT, ProposalKind.DECISION, 1
            ),
        ),
    )
    steps = _steps(proposals=OPEN, ledger=ledger)
    await steps.apply(DUE, link, KEY)
    assert (await steps.apply(DUE, link, new_tsid())).applied is False


async def test_전진하면_본_명제와_반응한_만큼의_끝점_변화와_커서를_옮긴다() -> None:
    """반응하는 사이 새로 쌓인 끝점 변화는 다음 구간을 위해 남깁니다."""
    reacted = EndpointChangeDto(
        str(OTHER_REASON.id), EndpointChange.CORRECT, ProposalKind.DECISION, 1
    )
    later = EndpointChangeDto(str(REASON.id), EndpointChange.RETRACT, ProposalKind.DECISION, 1)
    progress = _Progress(changes=[reacted, later])
    link = RelationLinkDto((DECISION.id,), (), (reacted,))
    await _steps(progress=progress).advance(NOTE, 8, link, KEY)
    assert (progress.linked, progress.changes, progress.relation_batches) == (
        {str(DECISION.id)},
        [later],
        8,
    )


async def test_다시_해도_같은_실패면_새_명제를_본_것으로_남긴다() -> None:
    """본 것으로 남기지 않으면 같은 요청에 같은 답이 오는 실패를 매 구간 다시 부릅니다."""
    link = await _steps(linker=_Linker(error=RuntimeError("모델"))).link(DUE)
    assert (set(link.new), link.edges) == ({DECISION.id, REASON.id}, ())


async def test_색인_임베딩이_안_끝난_새_명제는_다음_구간으로_미룬다() -> None:
    """지금 보면 의미 축 없이 판정된 채 본 것으로 남아 다시 묻지 않습니다."""
    progress = _Progress()
    progress.ready = {str(DECISION.id), str(OTHER_DECISION.id), str(OTHER_REASON.id)}
    link = await _steps(progress=progress, linker=_Linker(FOR)).link(DUE)
    assert REASON.id not in link.new


class _RejectingLedger(FakeRelationLedger):
    """HTTP 는 성공하지만 사건마다 거절 사유를 돌려줍니다."""

    async def save_all(
        self,
        note_id: Tsid,
        cycle_key: Tsid,
        events: Sequence[RelationEventVo],
        language: Language,
    ) -> tuple[str | None, ...]:
        return tuple("UNKNOWN_REVISION" for _ in events)


async def test_원장_인증_실패는_다시_하지_않고_소비한다() -> None:
    """401 은 다시 해도 같습니다. 다시 하면 회의 끝 마무리가 닫히지 않고 담당 만료마다 같은 요청을 보냅니다."""
    ledger = _BrokenLedger(RelationLedgerAuthError("401"))
    step = await _steps(ledger=ledger).apply(DUE, RelationLinkDto((), (EDGE,), ()), KEY)
    assert (step.applied, step.consumed) == (False, "RelationLedgerAuthError")


async def test_원장이_사건을_모두_거절하면_적용이_아니라_소비로_보고한다() -> None:
    """적용으로 보고하면 쓰이지 않은 관계가 지표에 성공으로 남습니다."""
    steps = _steps(proposals=OPEN, ledger=_RejectingLedger())
    step = await steps.apply(DUE, RelationLinkDto((DECISION.id,), (EDGE,), ()), KEY)
    assert (step.applied, step.consumed) == (False, "ledger_rejected:UNKNOWN_REVISION")


async def test_철회돼_스냅숏에_없는_끝점에도_적어_둔_판으로_반응한다() -> None:
    """스냅숏만 보면 그 끝점의 관계를 못 찾아, 철회가 관계를 무효로 만들지 못한 채 변화만 소비됩니다."""
    ledger = FakeRelationLedger(_history(OLD))
    retracted = EndpointChangeDto(
        str(OTHER_REASON.id), EndpointChange.RETRACT, OTHER_REASON.kind, OTHER_REASON.revision
    )
    snapshot_without_retracted = (DECISION, REASON, OTHER_DECISION)
    steps = _steps(proposals=snapshot_without_retracted, ledger=ledger)
    step = await steps.apply(DUE, RelationLinkDto((), (), (retracted,)), KEY)
    assert (step.applied, [e.edge for e in ledger.events[1:]]) == (True, [OLD])


async def test_같은_끝점이_한_구간에_두_번_바뀌어도_반응은_한_번만_쓴다() -> None:
    """원장은 사건마다 받아, 같은 반응을 두 번 보내면 이력에 두 번 남습니다."""
    ledger = FakeRelationLedger(_history(OLD))
    corrected = EndpointChangeDto(
        str(OTHER_REASON.id), EndpointChange.CORRECT, OTHER_REASON.kind, OTHER_REASON.revision
    )
    steps = _steps(proposals=OPEN, ledger=ledger)
    await steps.apply(DUE, RelationLinkDto((), (), (corrected, corrected)), KEY)
    assert len(ledger.events[1:]) == 1


@pytest.mark.parametrize(
    ("kind", "source_kind", "target_kind"),
    [
        ("SUPPORTS", ProposalKind.INSIGHT, ProposalKind.DECISION),
        ("CHALLENGES", ProposalKind.ISSUE, ProposalKind.DECISION),
        ("EXPLAINS", ProposalKind.INSIGHT, ProposalKind.STATUS_REPORT),
        ("ADDRESSES", ProposalKind.INSIGHT, ProposalKind.QUESTION),
        ("IMPLEMENTS", ProposalKind.ACTION_ITEM, ProposalKind.DECISION),
        ("DETAILS", ProposalKind.DECISION, ProposalKind.DECISION),
        ("UPDATES", ProposalKind.STATUS_REPORT, ProposalKind.ACTION_ITEM),
    ],
)
async def test_뒤에_도착한_명제의_일곱_관계가_검색부터_원장까지_보존된다(
    kind: str, source_kind: ProposalKind, target_kind: ProposalKind
) -> None:
    source = ProposalDto(new_tsid(), 1, source_kind, "새 근거", False, 2, 2)
    target = ProposalDto(new_tsid(), 1, target_kind, "기존 대상", False, 1, 1)
    edge = RelationEdgeVo(str(source.id), str(target.id), kind)
    progress = _Progress(linked=(target.id,))
    progress.ready = {str(source.id), str(target.id)}
    ledger = FakeRelationLedger()
    linker = _Linker(RelateAnswerDto((edge,)))
    steps = _steps(proposals=(source, target), linker=linker, progress=progress, ledger=ledger)
    result = await steps.link(DUE)
    await steps.apply(DUE, result, KEY)
    assert [event.edge for event in ledger.events] == [edge]
    assert edge in [c.edge for c in linker.requests[0].candidates]


async def test_부분_미판정은_정상_간선을_보존하고_해당_명제의_완료를_미룬다() -> None:
    progress = _Progress()
    answer = RelateAnswerDto((SUPPORTS,), frozenset({DECISION.id}))
    steps = _steps(linker=_Linker(answer), progress=progress)
    link = await steps.link(DUE)
    await steps.advance(NOTE, 8, link, KEY)
    assert link.edges == (SUPPORTS,)
    assert link.consumed == "partial_relation_judgment"
    assert progress.linked == {str(REASON.id)}


async def test_파싱_실패를_빈_정상_판정으로_숨기지_않는다() -> None:
    link = await _steps(linker=_Linker(None)).link(DUE)
    assert link.consumed == "ValueError"


async def test_부분_미판정_명제를_다음_주기에_재처리해도_정상_간선은_중복하지_않는다() -> None:
    progress, ledger = _Progress(), FakeRelationLedger()
    linker = _Linker(RelateAnswerDto((SUPPORTS,), frozenset({DECISION.id})))
    steps = _steps(linker=linker, progress=progress, ledger=ledger)
    first = await steps.link(DUE)
    await steps.apply(DUE, first, KEY)
    await steps.advance(NOTE, 8, first, KEY)
    challenge = RelationEdgeVo(str(REASON.id), str(DECISION.id), "CHALLENGES")
    linker.answer = RelateAnswerDto((SUPPORTS, challenge))
    second = await steps.link(DUE)
    next_key = new_tsid()
    await steps.apply(DUE, second, next_key)
    await steps.advance(NOTE, 9, second, next_key)
    assert (second.new, second.consumed, progress.linked, [e.edge for e in ledger.events]) == (
        (DECISION.id,),
        None,
        {str(DECISION.id), str(REASON.id)},
        [SUPPORTS, challenge],
    )
