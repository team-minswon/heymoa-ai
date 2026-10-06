"""대조 판정 항목 중 반영하면 안 되는 것은 그 항목만 버립니다."""

from heymoa.application.dto.meeting_analysis.agenda import (
    ConclusionChangeDraftDto,
    ReconciliationDraftDto,
)
from heymoa.application.dto.meeting_analysis.input import ProposalReferenceDto
from heymoa.application.dto.meeting_analysis.summary import SummarySentenceDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.meeting_analysis.agenda.agenda_readings import AgendaReading
from heymoa.application.services.meeting_analysis.agenda.agenda_reconciliation import (
    apply_reconciliation,
)


def _conclusion(n: int) -> SummarySentenceDto:
    return SummarySentenceDto(
        f"결론 {n} 입니다.",
        (ProposalReferenceDto(Tsid(n), 1),),
    )


def _piece(*numbers: int) -> AgendaReading:
    return AgendaReading("t", (), tuple(_conclusion(n) for n in numbers), (), 0)


PIECES = (_piece(1, 2), _piece(3))


def test_같은_조각_안의_두_결론을_짝지은_항목은_버리고_결론을_남깁니다() -> None:
    draft = ReconciliationDraftDto((ConclusionChangeDraftDto(1, 2, "1 에서 2 로 바꿨습니다."),))

    result = apply_reconciliation(draft, PIECES)

    assert (result.pieces, result.dropped) == (PIECES, 1)


def test_경위_문장이_빈_항목은_버리고_앞_결론을_남깁니다() -> None:
    draft = ReconciliationDraftDto((ConclusionChangeDraftDto(1, 3, "  "),))

    result = apply_reconciliation(draft, PIECES)

    assert (result.pieces, result.dropped) == (PIECES, 1)
