"""답변 규칙: 물음 바로 뒤의 대답을 옮긴 새 명제만 거릅니다."""

import pytest

from heymoa.application.dto.live import ChangeDto, CitationDto, UtteranceDto
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.services.live.screening import answers_question
from heymoa.domain.value_objects.proposals.change import CitationRole, Operation
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.transcript.utterance_text import is_question

SEGMENT = parse_tsid("0K9GVJT2C4Q2C")


def _line(sequence: int, text: str) -> UtteranceDto:
    return UtteranceDto(SEGMENT, sequence, text, None)


def _create(*lines: UtteranceDto, role: CitationRole = CitationRole.SUPPORTS) -> ChangeDto:
    return ChangeDto(
        output_ordinal=0,
        operation=Operation.CREATE,
        target=None,
        kind=ProposalKind.INSIGHT,
        content="명제",
        citations=tuple(CitationDto(line, role) for line in lines),
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("금요일에 배포할까요?", True),
        ("그거 괜찮나요", True),
        ("금요일에 배포합니다", False),
        ("Should we ship on Friday", True),
        ("Can you send the deck?", True),
        ("What do we do about the budget", True),
        ("How about Thursday", True),
        ("Isn't that too expensive", True),
        ("Can't we ship on Friday", True),
        ("Won't you join us", True),
        ("What's the plan for the launch", True),
        ("Can't wait for Friday", False),
        ("What we decided is to ship Friday", False),
        ("Do it by Friday", False),
        ("We should ship on Friday", False),
        ("When we launch, marketing takes over", False),
    ],
)
def test_물음의_끝을_가립니다(text: str, expected: bool) -> None:
    assert is_question(text) is expected


def test_물음_바로_뒤의_대답을_옮긴_새_명제는_답변입니다() -> None:
    lines = {1: _line(1, "배포는 언제 할까요?"), 2: _line(2, "금요일이요")}

    assert answers_question(_create(lines[2]), lines) is True


def test_근거가_물음이면_답변이_아닙니다() -> None:
    lines = {1: _line(1, "배포는 언제 할까요?"), 2: _line(2, "금요일은 어때요?")}

    assert answers_question(_create(lines[2]), lines) is False


def test_앞이_물음이_아니면_답변이_아닙니다() -> None:
    lines = {1: _line(1, "배포 이야기를 하죠"), 2: _line(2, "금요일에 배포합니다")}

    assert answers_question(_create(lines[2]), lines) is False


def test_참조만_있는_명제와_기존_명제_변경은_안_봅니다() -> None:
    lines = {1: _line(1, "배포는 언제 할까요?"), 2: _line(2, "금요일이요")}
    reference_only = _create(lines[2], role=CitationRole.REFERENCES)

    assert answers_question(reference_only, lines) is False
