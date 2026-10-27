"""회의 중 확정에 넣을 명제와 그 근거 발화를 읽습니다."""

from collections import OrderedDict
from collections.abc import Mapping

from heymoa.application.dto.agendas import DueNoteDto, SettleProposalDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.interfaces.live.source import LiveSource
from heymoa.domain.value_objects.language import Language
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["TranscriptTexts", "load_live_proposals", "load_live_inputs"]

_REMEMBERED_NOTES = 64
"""동시에 도는 회의보다 넉넉한 수입니다. 넘으면 가장 오래 안 쓴 회의를 잊고 다음에 처음부터 읽습니다."""


class TranscriptTexts:
    """회의마다 확정 전사를 sequence → 본문으로 기억하고, 다음에는 마지막으로 읽은 뒤만 이어 읽습니다.

    확정마다 전사 전체를 다시 받으면 회의 길이에 비례해 커집니다. 확정 전사는 바뀌지 않아 이어 읽어도 됩니다.
    """

    def __init__(self, source: LiveSource) -> None:
        self._source = source
        self._texts: OrderedDict[Tsid, dict[int, str]] = OrderedDict()

    async def load_texts(self, note_id: Tsid, sequence: int) -> Mapping[int, str]:
        """`sequence` 까지의 확정 전사(sequence → 본문)입니다."""
        texts = self._texts.pop(note_id, {})
        after = max(texts, default=0)
        while after < sequence:
            page = await self._source.load_segments(note_id, after_sequence=after)
            if not page.segments:
                break
            texts |= {s.sequence: s.text for s in page.segments}
            if max(texts) <= after:  # 앞으로 나아가지 않는 쪽이면 같은 쪽을 다시 받으므로 멈춥니다
                break
            after = max(texts)
        self._texts[note_id] = texts
        if len(self._texts) > _REMEMBERED_NOTES:
            self._texts.popitem(last=False)
        return texts


async def load_live_proposals(
    runs: LiveRuns, texts: TranscriptTexts, note: DueNoteDto
) -> tuple[SettleProposalDto, ...]:
    """열린 명제와 각 명제의 마지막 근거 발화입니다. 옛 실시간 안건 명제(`AGENDA`)는 넣지 않습니다."""
    proposals, _ = await load_live_inputs(runs, texts, note)
    return proposals


async def load_live_inputs(
    runs: LiveRuns, texts: TranscriptTexts, note: DueNoteDto
) -> tuple[tuple[SettleProposalDto, ...], Language]:
    """같은 스냅샷에서 열린 명제와 요청 언어를 함께 읽습니다."""
    watermark = note.watermark_sequence
    snapshot = await runs.load_batch_snapshot(
        note.note_id, from_sequence=watermark, to_sequence=watermark
    )
    lines = await texts.load_texts(note.note_id, watermark)
    proposals = tuple(
        SettleProposalDto(
            id=p.id,
            kind=p.kind,
            content=p.content,
            evidence_sequences=(p.last_evidence_sequence,),
            speaker="",
            evidence_text=lines.get(p.last_evidence_sequence, ""),
        )
        for p in snapshot.proposals
        if not p.closed and p.kind is not ProposalKind.AGENDA
    )

    return proposals, snapshot.language
