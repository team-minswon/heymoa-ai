"""apply 요청 조립 — 안쪽 말(`ChangeDto`)이 서버 계약(`ApplyTranscriptAnalysisRunRequest`)으로.

판정은 여기 없습니다. 연산 종류와 인용은 `derive_changes` 가 정했고, 이 어댑터는 이름을
옮겨 적을 뿐입니다. 그래서 검사할 것은 **필드가 제 자리에 있는가**뿐입니다.
"""

import json
from typing import cast

import pytest

from heymoa.application.dto.live import CitationDto, ProposalDto, UtteranceDto
from heymoa.application.dto.live.change import ChangeDto, ChangeResultDto, DroppedDto
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.domain.value_objects.proposals.change import CitationRole, DropReason, Operation
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.infrastructure.server.apply_request import JsonApplyRequestWriter, build_apply_request

QUESTION = ProposalDto(
    id=parse_tsid("0K9GVJT2C4Q2E"),
    revision=3,
    kind=ProposalKind.QUESTION,
    content="배포가 끝났나요?",
    closed=False,
    created_sequence=1,
    last_evidence_sequence=1,
)
DECISION = ProposalDto(
    id=parse_tsid("0K9GVJT2C4Q2B"),
    revision=2,
    kind=ProposalKind.DECISION,
    content="목요일에 배포한다",
    closed=False,
    created_sequence=1,
    last_evidence_sequence=1,
)
LINE = UtteranceDto(parse_tsid("0K9GVJT2C4Q2C"), 2, "금요일에 배포합니다", 1000)
EARLIER = UtteranceDto(parse_tsid("0K9GVJT2C4Q2F"), 1, "목요일 얘기", 0)
SUPPORTS = CitationDto(LINE, CitationRole.SUPPORTS)
CITED = {"segmentId": "0K9GVJT2C4Q2C", "role": "SUPPORTS"}


def _request(*changes: ChangeDto, drops: tuple[DroppedDto, ...] = ()) -> dict[str, object]:
    payload = build_apply_request(from_sequence=2, to_sequence=2, changes=changes, drops=drops)
    return cast(dict[str, object], json.loads(payload))


def _delta(change: ChangeDto) -> dict[str, object]:
    return cast(list[dict[str, object]], _request(change)["deltas"])[0]


def test_요청_최상위는_넷이고_ordinal은_없습니다() -> None:
    change = ChangeDto(0, Operation.CREATE, None, ProposalKind.DECISION, "금요일 배포", (SUPPORTS,))
    dropped = DroppedDto(1, DropReason.SEMANTIC_UNIT_LIMIT, {"kind": "ISSUE"})

    body = _request(change, drops=(dropped,))

    assert body == {
        "fromSequence": 2,
        "toSequence": 2,
        "deltas": [
            {
                "operation": "CREATE",
                "resultKind": "DECISION",
                "content": "금요일 배포",
                "citations": [CITED],
            }
        ],
        "drops": ["SEMANTIC_UNIT_LIMIT"],
    }


def test_기존_명제를_바꾸는_변경은_대상과_판_번호를_적습니다() -> None:
    """`expectedTargetRevision` 이 서버의 CAS 토큰입니다. 빠지면 남의 판을 덮습니다."""
    refutes = CitationDto(LINE, CitationRole.REFUTES)
    change = ChangeDto(
        0, Operation.CORRECT, DECISION, None, "금요일에 배포한다", (refutes, SUPPORTS)
    )

    assert _delta(change) == {
        "operation": "CORRECT",
        "targetProposalId": "0K9GVJT2C4Q2B",
        "expectedTargetRevision": 2,
        "content": "금요일에 배포한다",
        "citations": [{"segmentId": "0K9GVJT2C4Q2C", "role": "REFUTES"}, CITED],
    }


@pytest.mark.parametrize(
    ("operation", "content"),
    [(Operation.AMEND, "다듬은 결정"), (Operation.RETRACT, None), (Operation.REAFFIRM, None)],
)
def test_내용이_없는_변경은_content를_싣지_않습니다(
    operation: Operation, content: str | None
) -> None:
    role = CitationRole.RETRACTS if operation is Operation.RETRACT else CitationRole.SUPPORTS
    change = ChangeDto(0, operation, DECISION, None, content, (CitationDto(LINE, role),))

    delta = _delta(change)

    assert ("content" in delta, delta["operation"]) == (content is not None, operation.value)


def test_RESOLVE는_인용을_결과_명제_안에_둡니다() -> None:
    """질문 자체에는 인용이 없습니다. 최상위 `citations` 가 있으면 서버가 개수 위반으로 거절합니다."""
    results = (
        ChangeResultDto(0, ProposalKind.DECISION, "끝났다", (SUPPORTS,)),
        ChangeResultDto(
            1, ProposalKind.INSIGHT, "늦었다", (CitationDto(EARLIER, CitationRole.REFERENCES),)
        ),
    )
    change = ChangeDto(0, Operation.RESOLVE, QUESTION, None, None, (), results)

    assert _delta(change) == {
        "operation": "RESOLVE",
        "targetProposalId": "0K9GVJT2C4Q2E",
        "expectedTargetRevision": 3,
        "results": [
            {"resultKind": "DECISION", "content": "끝났다", "citations": [CITED]},
            {
                "resultKind": "INSIGHT",
                "content": "늦었다",
                "citations": [{"segmentId": "0K9GVJT2C4Q2F", "role": "REFERENCES"}],
            },
        ],
    }


def test_본문은_UTF_8_그대로_나갑니다() -> None:
    """서버가 NFC code point 로 길이를 셉니다. 이스케이프로 풀면 같은 문장이 다른 바이트가 됩니다."""
    change = ChangeDto(0, Operation.CREATE, None, ProposalKind.AGENDA, "Café", (SUPPORTS,))

    payload = build_apply_request(from_sequence=2, to_sequence=2, changes=(change,), drops=())

    assert b'"content":"Caf\xc3\xa9"' in payload


@pytest.mark.asyncio
async def test_처리_불가로_닫는_요청은_변경_없이_사유_하나만_싣는다() -> None:
    body = await JsonApplyRequestWriter().write_unprocessable(4, 9)

    assert json.loads(body) == {
        "fromSequence": 4,
        "toSequence": 9,
        "deltas": [],
        "drops": ["UNPROCESSABLE"],
    }
