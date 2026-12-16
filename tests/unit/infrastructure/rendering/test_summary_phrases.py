from heymoa.application.dto.agendas import SettleProposalDto, SettleRequestDto
from heymoa.application.dto.meeting_analysis.prose import AgendaProseDraftDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.language import Language
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.infrastructure.agent.agendas.model_io import (
    SettleOutput,
    SettlePhrases,
    to_summary_answer,
)
from heymoa.infrastructure.agent.analysis.outputs.prose import prose_output
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.rendering.meeting_summary import SummaryPhrases

_ENGLISH = load_policies(language=Language.EN).phrases


def test_영어_문구_묶음이_요약과_확정_문구를_모두_갖습니다() -> None:
    SettlePhrases.from_phrases(_ENGLISH)

    assert SummaryPhrases.from_phrases(_ENGLISH, Language.EN).untitled(3) == "Agenda 3"


def test_한국어_대체_제목은_그대로입니다() -> None:
    korean = SummaryPhrases.from_phrases(load_policies().phrases, Language.KO)

    assert korean.untitled(3) == "안건 3"


def test_영어_안건_해석은_영어_제목과_요약을_남깁니다() -> None:
    output = prose_output(1).model_validate(
        {
            "title": "Launch date",
            "agenda_summary": "The team agreed to launch on Friday.",
            "proposals": ["P1"],
        }
    )

    assert output.to_draft(Language.EN) == AgendaProseDraftDto(
        "Launch date", "The team agreed to launch on Friday.", (1,)
    )


def test_영어_확정은_새_안건의_영어_제목을_남깁니다() -> None:
    proposal = SettleProposalDto(
        Tsid(1), ProposalKind.DECISION, "Launch on Friday", (3,), "A", "Let's launch Friday"
    )
    request = SettleRequestDto((proposal,), (), ())
    output = SettleOutput.model_validate(
        {
            "agendas": [{"id": 1, "title": "Launch plan", "status": "DONE"}],
            "members": [{"p": "P1", "agenda": 1}],
        }
    )

    answer = to_summary_answer(output, request, language=Language.EN)

    assert answer.agendas[0].title == "Launch plan"
