"""회의 중 확정 한 번입니다. 명제를 읽고, 확정하고, server 에 쓰고, 제목 색인을 맞춥니다."""

import logging

from heymoa.application.dto.agendas import DueNoteDto, NoteAgendasDto
from heymoa.application.interfaces.agendas import AgendaIndex, AgendaSettler, NoteAgendas
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.policies.agendas import AgendaSettlePolicy
from heymoa.application.services.agendas.inputs import (
    build_fresh_request,
    build_incremental_request,
)
from heymoa.application.services.agendas.live_inputs import TranscriptTexts, load_live_proposals
from heymoa.application.services.agendas.resolve import to_note_agendas

__all__ = ["LiveAgendaSettlement"]

logger = logging.getLogger(__name__)


class LiveAgendaSettlement:
    def __init__(
        self,
        agendas: NoteAgendas,
        runs: LiveRuns,
        texts: TranscriptTexts,
        settler: AgendaSettler,
        index: AgendaIndex,
        policy: AgendaSettlePolicy,
    ) -> None:
        self._agendas = agendas
        self._runs = runs
        self._texts = texts
        self._settler = settler
        self._index = index
        self._policy = policy

    async def settle_note(self, note: DueNoteDto) -> NoteAgendasDto | None:
        """회의 하나의 안건을 확정해 server 에 쓰고 색인을 맞춥니다. 색인 실패는 쓰기를 되돌리지 않습니다.

        Returns:
            server 가 받은 안건 묶음. 명제가 없거나 빈 답으로 끝나 쓰지 않았으면 None 입니다.

        Raises:
            NoteMeetingEndedError: 그사이 회의가 끝났습니다. 회의 뒤 확정이 맡습니다.
        """
        settled = await self._settle(note)
        if settled is None:
            return None
        saved = await self._agendas.save_agendas(note.note_id, settled)
        try:
            await self._index.save_titles(note.note_id, saved)
        except Exception as error:  # noqa: BLE001 — 색인 실패가 안건 쓰기를 되돌리지 않습니다
            logger.warning(
                "안건 색인 실패: note_id=%s error=%s", note.note_id, type(error).__name__
            )
        return saved

    async def _settle(self, note: DueNoteDto) -> NoteAgendasDto | None:
        """명제가 적으면 새로, 많아지면 직전 결과에서 이어 확정합니다."""
        prior = await self._agendas.load_agendas(note.note_id)
        proposals = await load_live_proposals(self._runs, self._texts, note)
        if not proposals:
            return None
        if len(proposals) < self._policy.fresh_until_proposals:
            request, numbering = build_fresh_request(proposals)
        else:
            request, numbering = build_incremental_request(
                prior, proposals, self._policy.representatives
            )
        answer = await self._settler.settle_agendas(request, str(note.note_id))
        if answer is None:
            return None
        ids = [p.id for p in proposals]
        return to_note_agendas(prior, numbering, request, answer, ids, note.watermark_sequence)
