import json

from heymoa.application.dto.live import (
    ModelInputDto,
    ProposalDto,
    ShortlistedProposalDto,
    UtteranceDto,
)
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.domain.value_objects.proposals.proposal import ProposalKind, SelectionChannel
from heymoa.infrastructure.agent.live.inputs.render import render_model_input

_SEGMENT_ID = parse_tsid("0HZX2K7M9Q4AH")
_PROPOSAL_IDS = ("0K9GVJT2C4Q2B", "0K9GVJT2C4Q2C", "0K9GVJT2C4Q2D")


def _utterance(sequence: int, text: str) -> UtteranceDto:
    return UtteranceDto(_SEGMENT_ID, sequence, text, None)


def _proposal(number: int, content: str, kind: ProposalKind = ProposalKind.DECISION) -> ProposalDto:
    return ProposalDto(parse_tsid(_PROPOSAL_IDS[number - 1]), 3, kind, content, False, 1, 1)


def _render(
    *proposals: ProposalDto,
    window: tuple[str, ...] = ("이전 맥락",),
    batch: tuple[str, ...] = ("금요일에 배포합니다",),
) -> dict:  # type: ignore[type-arg]
    model_input = ModelInputDto(
        window=tuple(_utterance(i, t) for i, t in enumerate(window, start=1)),
        batch=tuple(_utterance(i, t) for i, t in enumerate(batch, start=1)),
        proposals=tuple(
            ShortlistedProposalDto(p, SelectionChannel.IDENTIFIER, ()) for p in proposals
        ),
    )
    return json.loads(render_model_input(model_input))  # type: ignore[no-any-return]


def test_입력은_전사와_명제_셋만_보낸다() -> None:
    assert set(_render(_proposal(1, "목요일에 배포한다"))) == {
        "WINDOW",
        "BATCH_LINES",
        "candidates",
    }


def test_줄_번호는_이번_발화_안_1부터다() -> None:
    payload = _render(batch=("첫 발화", "둘째 발화"))

    assert [item["line"] for item in payload["BATCH_LINES"]] == [1, 2]


def test_앞_맥락은_자기_번호_공간에서_1부터다() -> None:
    payload = _render(window=("앞 맥락 하나", "앞 맥락 둘"))

    assert payload["WINDOW"] == [
        {"line": 1, "text": "앞 맥락 하나"},
        {"line": 2, "text": "앞 맥락 둘"},
    ]


def test_명제는_id가_아니라_슬롯으로_보낸다() -> None:
    payload = _render(_proposal(1, "하나"), _proposal(2, "둘"))

    assert [item["slot"] for item in payload["candidates"]] == [1, 2]


def test_명제는_id_없이_현재_revision을_보낸다() -> None:
    payload = _render(_proposal(1, "하나"))

    assert payload["candidates"][0] == {
        "slot": 1,
        "revision": 3,
        "kind": "DECISION",
        "content": "하나",
    }


def test_발화_식별자가_새지_않는다() -> None:
    rendered = json.dumps(_render(_proposal(1, "하나")), ensure_ascii=False)

    assert _SEGMENT_ID.to_string() not in rendered and _PROPOSAL_IDS[0] not in rendered
