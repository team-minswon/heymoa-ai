from heymoa.application.dto.agendas import SettleProposalDto
from heymoa.application.dto.relations import RelateRequestDto, Stance
from heymoa.application.identifiers.tsid import new_tsid
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.agent.live.link.relate_call import (
    _to_answer,
    relate_output,
    render_relate_request,
)

A = SettleProposalDto(new_tsid(), ProposalKind.INSIGHT, "단가가 낮다", (1,), "", "싸요")
B = SettleProposalDto(new_tsid(), ProposalKind.DECISION, "공급사를 바꾼다", (2,), "", "바꿉시다")
REQUEST = RelateRequestDto((A, B), (B.id,), {B.id: (A.id,)})


def test_입력에_새_명제와_후보_번호를_싣는다() -> None:
    assert render_relate_request(REQUEST).endswith(
        "NEW_SUMMARIES: P2\n\nRELATION_CANDIDATES:\nP2: P1"
    )


def test_없는_후보_번호는_고르지_않은_것으로_둔다() -> None:
    output = relate_output(["P2"]).model_validate({"r": [{"n": "P2", "p": "P9", "e": "+"}]})
    answer = _to_answer(output, {"P1": A.id, "P2": B.id})
    assert (answer.cells[0].partner, answer.cells[0].stance) == (None, Stance.FOR)
