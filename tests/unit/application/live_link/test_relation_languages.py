"""관계 후보를 고른 뒤에도 스냅샷의 언어가 유지되는지 확인합니다."""

from dataclasses import replace

from heymoa.application.dto.live.segments import SegmentPageDto
from heymoa.application.services.agendas.live_inputs import TranscriptTexts
from heymoa.application.services.live_link.relation_link import RelationLinkSteps
from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.agent.languages import ByLanguageRelationLinker
from tests.doubles.live_context import FakeLiveRuns, FakeLiveSource
from tests.doubles.ports import SnapshotShortlistIndex
from tests.doubles.relations import FakeRelationLedger
from tests.unit.application.live_link.test_relation_steps import (
    DECISION,
    DUE,
    FOR,
    NOTE,
    POLICIES,
    REASON,
    RELATIONS,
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
        RELATIONS,
    )
    await flow.link(DUE)
    assert (len(ko.requests), [request.language for request in en.requests]) == (0, [Language.EN])
