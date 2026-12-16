"""같은 스냅샷의 언어가 실시간 확정까지 이어지는지 확인합니다."""

from dataclasses import replace

from heymoa.application.services.agendas.live_inputs import TranscriptTexts
from heymoa.application.services.agendas.live_settlement import LiveAgendaSettlement
from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.agent.languages import ByLanguageAgendaSettler
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.live_context import FakeLiveRuns
from tests.unit.application.agendas.test_live_settlement import (
    DUE,
    _Agendas,
    _Index,
    _runs,
    _Settler,
    _Source,
)


async def test_영어_스냅샷의_안건_확정은_영어_구현만_부릅니다() -> None:
    snapshot = _runs().snapshot_result
    assert snapshot is not None
    ko, en = _Settler(None), _Settler(None)
    flow = LiveAgendaSettlement(
        _Agendas(),
        FakeLiveRuns(replace(snapshot, language=Language.EN)),
        TranscriptTexts(_Source()),
        ByLanguageAgendaSettler({Language.KO: ko, Language.EN: en}),
        _Index(),
        load_policies().agendas,
    )
    await flow.settle(DUE)
    assert (len(ko.requests), [request.language for request in en.requests]) == (0, [Language.EN])
