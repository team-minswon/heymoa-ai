"""관계 후보를 고른 뒤에도 스냅샷의 언어가 유지되는지 확인합니다."""

from dataclasses import replace

from heymoa.application.dto.live.segments import SegmentPageDto
from heymoa.application.services.agendas.live_inputs import TranscriptTexts
from heymoa.application.services.live_link.relation_link import RelationLinkDto, RelationLinkSteps
from heymoa.domain.value_objects.language import Language
from heymoa.domain.value_objects.relations.lifecycle import RelationEdgeVo
from heymoa.infrastructure.agent.languages import ByLanguageRelationLinker
from tests.doubles.live_context import FakeLiveRuns, FakeLiveSource
from tests.doubles.ports import SnapshotShortlistIndex
from tests.doubles.relations import FakeRelationLedger
from tests.unit.application.live_link.test_relation_steps import (
    BY_LANGUAGE,
    DECISION,
    DUE,
    EDGE,
    FOR,
    KEY,
    NOTE,
    POLICIES,
    REASON,
    _Agendas,
    _Linker,
    _Progress,
    _Queue,
    _snapshot,
)


async def test_영어_스냅샷의_관계_입력은_영어_구현으로_갑니다() -> None:
    ko, en = _Linker(FOR), _Linker(FOR)
    snapshot = replace(_snapshot((DECISION, REASON)), language=Language.EN)
    flow = RelationLinkSteps(
        FakeLiveRuns(snapshot),
        TranscriptTexts(FakeLiveSource(pages={NOTE: SegmentPageDto(NOTE, False, None, ())})),
        SnapshotShortlistIndex(),
        _Agendas(),
        ByLanguageRelationLinker({Language.KO: ko, Language.EN: en}),
        _Progress(),
        FakeRelationLedger(),
        _Queue(),
        POLICIES.agendas,
        BY_LANGUAGE,
    )
    await flow.link(DUE)
    assert (len(ko.requests), [request.language for request in en.requests]) == (0, [Language.EN])


def _english_steps(ledger: FakeRelationLedger) -> RelationLinkSteps:
    snapshot = replace(_snapshot((DECISION, REASON)), language=Language.EN)
    return RelationLinkSteps(
        FakeLiveRuns(snapshot),
        TranscriptTexts(FakeLiveSource(pages={NOTE: SegmentPageDto(NOTE, False, None, ())})),
        SnapshotShortlistIndex(),
        _Agendas(),
        _Linker(FOR),
        _Progress(),
        ledger,
        _Queue(),
        POLICIES.agendas,
        BY_LANGUAGE,
    )


async def test_영어_노트의_새_관계_사유는_영어_라벨입니다() -> None:
    ledger = FakeRelationLedger()
    await _english_steps(ledger).apply(DUE, RelationLinkDto((DECISION.id,), (EDGE,), ()), KEY)
    assert [e.reason for e in ledger.events] == ["Reason for decision"]


async def test_영어_노트의_사건은_영어로_원장에_보냅니다() -> None:
    ledger = FakeRelationLedger()
    await _english_steps(ledger).apply(DUE, RelationLinkDto((DECISION.id,), (EDGE,), ()), KEY)
    assert ledger.languages == [Language.EN]


async def test_영어_노트에서_따로_적은_사유가_없는_관계의_사유는_영어_라벨입니다() -> None:
    ledger = FakeRelationLedger()
    challenges = RelationEdgeVo(str(REASON.id), str(DECISION.id), "CHALLENGES")
    await _english_steps(ledger).apply(DUE, RelationLinkDto((DECISION.id,), (challenges,), ()), KEY)
    assert [e.reason for e in ledger.events] == ["Counter-evidence"]
