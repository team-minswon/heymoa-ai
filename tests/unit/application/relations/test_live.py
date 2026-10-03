from collections.abc import Mapping, Sequence
from dataclasses import replace

from heymoa.application.dto.live import LiveSnapshotDto, ProposalDto, UtteranceDto
from heymoa.application.dto.live.change import ChangeDto
from heymoa.application.dto.relations import RelationQueryDto
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.proposal_index import (
    ProposalIndexReader,
    ProposalScoreDto,
    RelatedQueryDto,
    ShortlistQueryDto,
)
from heymoa.application.interfaces.relations import RelationJudge
from heymoa.application.policies.relations import RelationPolicy
from heymoa.application.services.relations.live import build_relation_cycle
from heymoa.application.services.relations.stage import RelationCycle, RelationStage
from heymoa.domain.value_objects.change import Operation
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.live_context import FakeLiveProgresses
from tests.doubles.relations import FakeRelationLedger

_POLICY = load_policies().relations
_NOTE = parse_tsid("0K9GVJT2C4Q2A")


def _proposal(number: int, created: int, **overrides: object) -> ProposalDto:
    values: dict[str, object] = {
        "id": Tsid(number),
        "revision": 1,
        "kind": ProposalKind.DECISION,
        "content": f"명제 {number}",
        "closed": False,
        "created_sequence": created,
        "last_evidence_sequence": created,
    }
    values.update(overrides)
    return ProposalDto(**values)  # type: ignore[arg-type]


class _Index(ProposalIndexReader):
    """명제 번호 → 표면형 점수를 질의마다 그대로 돌려주고, 받은 질의를 남깁니다."""

    def __init__(self, surface: Mapping[int, float] | None = None) -> None:
        self.calls: list[tuple[RelatedQueryDto, ...]] = []
        self._surface = surface or {}

    async def find_scores(self, probe: ShortlistQueryDto) -> tuple[ProposalScoreDto, ...]:
        raise AssertionError("관계 후보는 measure_related 로 잽니다")

    async def find_related_scores(
        self, note_id: Tsid, probes: Sequence[RelatedQueryDto]
    ) -> tuple[tuple[ProposalScoreDto, ...], ...]:
        self.calls.append(tuple(probes))
        measured = tuple(
            ProposalScoreDto(Tsid(number), surface, None)
            for number, surface in self._surface.items()
        )
        return tuple(measured for _ in probes)


class _NoJudge(RelationJudge):
    async def judge_relations(self, query: RelationQueryDto) -> Mapping[str, Sequence[int]]:
        raise AssertionError("cycle 을 만들 때는 판정하지 않습니다")


async def _cycle(
    snapshot: LiveSnapshotDto,
    judged: frozenset[str] = frozenset(),
    changes: Sequence[ChangeDto] = (),
    policy: RelationPolicy = _POLICY,
    index: ProposalIndexReader | None = None,
) -> RelationCycle | None:
    stage = RelationStage(
        FakeRelationLedger(),
        FakeLiveProgresses(),
        _NoJudge(),
        policy,
        index or _Index(),
        load_policies().live.retrieval,
    )
    return await build_relation_cycle(snapshot, judged, changes, stage)


def _snapshot(*proposals: ProposalDto, from_sequence: int = 5) -> LiveSnapshotDto:
    batch = tuple(
        UtteranceDto(Tsid(100 + sequence), sequence, "전사", None)
        for sequence in range(from_sequence, from_sequence + 2)
    )
    return LiveSnapshotDto(
        note_id=_NOTE,
        meeting_ended=False,
        max_sequence=from_sequence + 1,
        boundary_sequence=None,
        from_sequence=from_sequence,
        to_sequence=from_sequence + 1,
        context_from_sequence=None,
        window=(),
        batch=batch,
        proposals=proposals,
    )


async def test_판정받지_않은_명제는_생긴_구간과_관계없이_전부_도착입니다() -> None:
    snapshot = _snapshot(_proposal(1, 1), _proposal(2, 3), _proposal(3, 4))
    cycle = await _cycle(snapshot)
    assert cycle is not None
    assert [arrival.proposition for arrival in cycle.arrivals] == [
        Tsid(1).to_string(),
        Tsid(2).to_string(),
        Tsid(3).to_string(),
    ]


async def test_판정받은_명제는_도착이_아닙니다() -> None:
    snapshot = _snapshot(_proposal(1, 1), _proposal(2, 3))
    cycle = await _cycle(snapshot, frozenset({Tsid(1).to_string()}))
    assert cycle is not None
    assert [arrival.proposition for arrival in cycle.arrivals] == [Tsid(2).to_string()]


async def test_같은_cycle의_도착끼리_서로_후보가_됩니다() -> None:
    snapshot = _snapshot(_proposal(1, 1), _proposal(2, 3), _proposal(3, 4))
    cycle = await _cycle(snapshot, frozenset({Tsid(1).to_string()}))
    assert cycle is not None
    assert cycle.arrivals[0].scope.cycle_group == (Tsid(2).to_string(), Tsid(3).to_string())


async def test_도착은_상한까지_먼저_생긴_것부터_묻습니다() -> None:
    snapshot = _snapshot(_proposal(2, 4), _proposal(1, 1))
    policy = _POLICY.model_copy(update={"max_arrivals": 1})
    cycle = await _cycle(snapshot, policy=policy)
    assert cycle is not None
    assert [arrival.proposition for arrival in cycle.arrivals] == [Tsid(1).to_string()]


async def test_닫힌_명제는_도착도_후보도_아닙니다() -> None:
    snapshot = _snapshot(_proposal(1, 3, closed=True), _proposal(2, 1))
    cycle = await _cycle(snapshot)
    assert cycle is not None
    assert [arrival.proposition for arrival in cycle.arrivals] == [Tsid(2).to_string()]


async def test_도착도_끝점_변화도_없으면_관계_단계를_부르지_않습니다() -> None:
    assert await _cycle(_snapshot()) is None


async def test_도착_상한에_밀린_명제_수를_싣습니다() -> None:
    snapshot = _snapshot(_proposal(1, 1), _proposal(2, 3), _proposal(3, 4))
    policy = _POLICY.model_copy(update={"max_arrivals": 1})
    cycle = await _cycle(snapshot, policy=policy)
    assert cycle is not None
    assert cycle.deferred == 2


async def test_모두_판정받았고_끝점_변화도_없으면_관계_단계를_부르지_않습니다() -> None:
    snapshot = _snapshot(_proposal(1, 1))
    assert await _cycle(snapshot, frozenset({Tsid(1).to_string()})) is None


async def test_끝점_변화만_있어도_cycle을_냅니다() -> None:
    target = _proposal(1, 5)
    change = ChangeDto(1, Operation.CORRECT, target, None, "고칩니다", ())
    cycle = await _cycle(_snapshot(target), frozenset({target.id.to_string()}), (change,))
    assert cycle is not None
    assert (cycle.arrivals, len(cycle.changes)) == ((), 1)


async def test_도착에_가장_늦은_근거_발화의_원문을_싣습니다() -> None:
    evidence = UtteranceDto(Tsid(200), 3, "캐시를 바꾸기로 했습니다", None)
    snapshot = replace(_snapshot(_proposal(1, 3)), window=(evidence,))
    cycle = await _cycle(snapshot)
    assert cycle is not None
    assert cycle.arrivals[0].utterance == "캐시를 바꾸기로 했습니다"


async def test_근거_발화가_스냅숏에_없으면_원문을_비웁니다() -> None:
    cycle = await _cycle(_snapshot(_proposal(1, 3)))
    assert cycle is not None
    assert cycle.arrivals[0].utterance == ""


async def test_검색_몫은_색인이_잰_축으로_고릅니다() -> None:
    snapshot = _snapshot(_proposal(1, 1), _proposal(2, 2), _proposal(3, 4))
    policy = _POLICY.model_copy(update={"retrieval_candidates": 1})
    judged = frozenset({Tsid(1).to_string(), Tsid(2).to_string()})
    cycle = await _cycle(snapshot, judged, policy=policy, index=_Index({1: 0.9, 2: 0.0}))
    assert cycle is not None
    assert cycle.arrivals[0].scope.retrieved == (Tsid(1).to_string(),)


async def test_색인이_모르는_명제만_있으면_최근_근거순입니다() -> None:
    snapshot = _snapshot(_proposal(1, 1), _proposal(2, 2), _proposal(3, 4))
    policy = _POLICY.model_copy(update={"retrieval_candidates": 1})
    judged = frozenset({Tsid(1).to_string(), Tsid(2).to_string()})
    cycle = await _cycle(snapshot, judged, policy=policy)
    assert cycle is not None
    assert cycle.arrivals[0].scope.retrieved == (Tsid(2).to_string(),)


async def test_색인은_도착_수와_관계없이_한_번_부릅니다() -> None:
    index = _Index()
    await _cycle(_snapshot(_proposal(1, 1), _proposal(2, 3), _proposal(3, 4)), index=index)
    assert [len(probes) for probes in index.calls] == [3]


async def test_질의는_명제_본문과_근거_발화입니다() -> None:
    evidence = UtteranceDto(Tsid(200), 3, "캐시를 바꾸기로 했습니다", None)
    index = _Index()
    await _cycle(replace(_snapshot(_proposal(1, 3)), window=(evidence,)), index=index)
    assert index.calls[0][0].text == "명제 1 캐시를 바꾸기로 했습니다"


async def test_닫힌_명제와_도착은_검색_몫에_없습니다() -> None:
    snapshot = _snapshot(_proposal(1, 1, closed=True), _proposal(2, 2), _proposal(3, 4))
    judged = frozenset({Tsid(2).to_string()})
    cycle = await _cycle(snapshot, judged, index=_Index({1: 0.9, 3: 0.9}))
    assert cycle is not None
    assert cycle.arrivals[0].scope.retrieved == (Tsid(2).to_string(),)


async def test_도착이_없으면_색인을_부르지_않습니다() -> None:
    target = _proposal(1, 5)
    change = ChangeDto(1, Operation.CORRECT, target, None, "고칩니다", ())
    index = _Index()
    await _cycle(_snapshot(target), frozenset({target.id.to_string()}), (change,), index=index)
    assert index.calls == []
