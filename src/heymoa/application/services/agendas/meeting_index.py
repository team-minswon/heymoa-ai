"""회의 뒤 확정한 안건이 server 에 들어가면 제목 색인을 맞춥니다."""

import logging

from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.dto.meeting_analysis.run import MeetingAnalysisRunDto
from heymoa.application.interfaces.agendas import AgendaIndex, NoteAgendas
from heymoa.application.interfaces.meeting_analysis import MeetingResultNotifier
from heymoa.application.policies.callback import CallbackTarget

__all__ = ["AgendaIndexingNotifier"]

logger = logging.getLogger(__name__)


class AgendaIndexingNotifier(MeetingResultNotifier):
    """결과를 보낸 뒤, 요약이 실렸으면 server 안건 행을 다시 읽어 색인에 넣습니다.

    회의 중 확정이 한 번도 돌지 않은 짧은 회의도, 회의 뒤에 바뀐 제목도 여기서 색인에 들어갑니다. 새 안건의
    id 는 server 가 매기므로 보낸 결과가 아니라 server 행을 읽습니다. 색인 실패는 결과 전달을 되돌리지 않습니다.
    """

    def __init__(
        self, notifier: MeetingResultNotifier, agendas: NoteAgendas, index: AgendaIndex
    ) -> None:
        self._notifier = notifier
        self._agendas = agendas
        self._index = index

    async def notify(self, run: MeetingAnalysisRunDto, target: CallbackTarget) -> None:
        await self._notifier.notify(run, target)
        await self._index_agendas(run)

    async def notify_progress(self, run: MeetingAnalysisRunDto, target: CallbackTarget) -> None:
        await self._notifier.notify_progress(run, target)
        await self._index_agendas(run)

    async def _index_agendas(self, run: MeetingAnalysisRunDto) -> None:
        if not any(r.region is AnalysisRegion.SUMMARY and r.failure is None for r in run.results):
            return
        try:
            agendas = await self._agendas.load_agendas(run.note_id)
            await self._index.save_titles(run.note_id, agendas)
        except Exception as error:  # noqa: BLE001 — 색인 실패가 결과 전달을 되돌리지 않습니다
            logger.warning(
                "회의 뒤 안건 색인 실패: note_id=%s error=%s", run.note_id, type(error).__name__
            )
