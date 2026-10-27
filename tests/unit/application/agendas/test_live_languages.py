"""같은 스냅샷의 언어가 실시간 확정과 끝 마무리까지 이어지는지 확인합니다."""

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


async def test_영어_스냅샷의_주기_확정과_끝_마무리는_영어_구현만_부릅니다() -> None:
    snapshot = _runs().snapshot_result
    assert snapshot is not None
    ko, en, ko_close, en_close = (_Settler(None) for _ in range(4))
    flow = LiveAgendaSettlement(
        _Agendas(),
        FakeLiveRuns(replace(snapshot, language=Language.EN)),
        TranscriptTexts(_Source()),
        ByLanguageAgendaSettler({Language.KO: ko, Language.EN: en}),
        ByLanguageAgendaSettler({Language.KO: ko_close, Language.EN: en_close}),
        _Index(),
        load_policies().agendas,
    )
    await flow.settle(DUE)
    await flow.settle_closing(DUE)
    assert (
        len(ko.requests),
        len(ko_close.requests),
        [request.language for request in en.requests],
        [request.language for request in en_close.requests],
    ) == (0, 0, [Language.EN], [Language.EN])
