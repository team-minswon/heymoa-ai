"""대조 판정 항목 중 반영하면 안 되는 것은 그 항목만 버립니다."""

from heymoa.application.dto.meeting_analysis.agenda import (
    ConclusionChangeDraftDto,
    ReconciliationDraftDto,
    ReconciliationInputDto,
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
REQUEST = ReconciliationInputDto(
    tuple((index, s) for index, piece in enumerate(PIECES) for s in piece.conclusions)
)


def test_같은_조각_안의_두_결론을_짝지은_항목은_버리고_결론을_남깁니다() -> None:
    draft = ReconciliationDraftDto((ConclusionChangeDraftDto(1, 2, "1 에서 2 로 바꿨습니다."),))

    result = apply_reconciliation(draft, REQUEST, PIECES)

    assert (result.pieces, result.dropped) == (PIECES, 1)


def test_경위_문장이_빈_항목은_버리고_앞_결론을_남깁니다() -> None:
    draft = ReconciliationDraftDto((ConclusionChangeDraftDto(1, 3, "  "),))

    result = apply_reconciliation(draft, REQUEST, PIECES)

    assert (result.pieces, result.dropped) == (PIECES, 1)


def test_결론을_뺀_조각도_남은_결론과_경위를_조각의_원래_순서로_둡니다() -> None:
    """대조 번호는 마지막으로 다룬 순서라 조각 안 순서와 다를 수 있습니다. 고친 조각만 순서가 바뀌면 안 됩니다."""
    pieces = (_piece(1, 2, 3, 4), _piece(5))
    # 조각 0 의 결론이 대조에서는 4, 1, 3, 2 순으로 섰습니다.
    order = (3, 0, 2, 1)
    request = ReconciliationInputDto(
        (*((0, pieces[0].conclusions[i]) for i in order), (1, pieces[1].conclusions[0]))
    )
    draft = ReconciliationDraftDto(
        (
            ConclusionChangeDraftDto(3, 5, "3 에서 5 로 바꿨습니다."),
            ConclusionChangeDraftDto(4, 5, "2 에서 5 로 바꿨습니다."),
        )
    )

    result = apply_reconciliation(draft, request, pieces)

    first = result.pieces[0]
    assert ([s.text for s in first.conclusions], [s.text for s in first.description]) == (
        ["결론 1 입니다.", "결론 4 입니다."],
        ["2 에서 5 로 바꿨습니다.", "3 에서 5 로 바꿨습니다."],
    )
