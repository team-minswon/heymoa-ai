"""회의 뒤 결과를 보낸 뒤 server 안건 행으로 제목 색인을 맞춥니다."""

from heymoa.application.dto.agendas import AgendaDto, NoteAgendasDto
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion, RegionFailureDto
from heymoa.application.dto.meeting_analysis.run import (
    ArchivedRegionDto,
    MeetingAnalysisRunDto,
    MeetingRunStatus,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.agendas import AgendaIndex
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.services.agendas.meeting_index import AgendaIndexingNotifier

NOTE = Tsid(200)
TARGET = CallbackTarget("https://server.test/callback", None)
ROW = NoteAgendasDto(9, (AgendaDto(Tsid(7), None, "예산", False, (Tsid(8),)),))
SUMMARY = ArchivedRegionDto(AnalysisRegion.SUMMARY, Tsid(20), b"{}", None)
FAILED = ArchivedRegionDto(AnalysisRegion.SUMMARY, None, None, RegionFailureDto("FAILED", "실패"))


def _run(*results: ArchivedRegionDto) -> MeetingAnalysisRunDto:
    return MeetingAnalysisRunDto(
        Tsid(1),
        Tsid(2),
        "input-1",
        frozenset({AnalysisRegion.SUMMARY}),
        "https://server.test/callback",
        b"input",
        MeetingRunStatus.TERMINAL,
        None,
        results,
        NOTE,
        Tsid(201),
    )


class _Notifier:
    def __init__(self) -> None:
        self.sent = 0

    async def notify(self, run: MeetingAnalysisRunDto, target: CallbackTarget) -> None:
        self.sent += 1

    async def notify_progress(self, run: MeetingAnalysisRunDto, target: CallbackTarget) -> None:
        self.sent += 1


class _Agendas:
    async def load_agendas(self, note_id: Tsid) -> NoteAgendasDto:
        return ROW

    async def save_agendas(self, note_id: Tsid, agendas: NoteAgendasDto) -> NoteAgendasDto:
        raise AssertionError("색인은 server 행을 쓰지 않습니다")


class _Index(AgendaIndex):
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.saved: list[NoteAgendasDto] = []

    async def save_titles(self, note_id: Tsid, agendas: NoteAgendasDto) -> None:
        if self.error is not None:
            raise self.error
        self.saved.append(agendas)


async def test_요약이_실린_결과를_보내면_server_행으로_색인을_맞춥니다() -> None:
    index = _Index()
    await AgendaIndexingNotifier(_Notifier(), _Agendas(), index).notify_progress(
        _run(SUMMARY), TARGET
    )
    assert index.saved == [ROW]


async def test_요약이_실패했으면_색인을_건드리지_않습니다() -> None:
    index = _Index()
    await AgendaIndexingNotifier(_Notifier(), _Agendas(), index).notify(_run(FAILED), TARGET)
    assert index.saved == []


async def test_색인이_실패해도_결과_전달은_끝납니다() -> None:
    notifier = _Notifier()
    indexing = AgendaIndexingNotifier(notifier, _Agendas(), _Index(RuntimeError("embed down")))
    await indexing.notify(_run(SUMMARY), TARGET)
    assert notifier.sent == 1
