"""답의 인용 표식 `[N3]` 을 걷어내고 읽습니다.

**스트림으로 걷은 것과 한꺼번에 걷은 것이 같아야 합니다.** 흘린 델타를 이은 것이 곧
`TurnFinished.content` 라는 불변식이 여기에 걸려 있고, 조각이 어디서 갈리든 같아야 합니다.
"""

from collections.abc import Callable

import pytest
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage

from heymoa.application.services.chat.chat_references import ChatReferences
from heymoa.infrastructure.agent.chatbot.citation_marks import (
    MarkStripper,
    cited_answer,
    claims_of,
    strip_marks,
)
from heymoa.infrastructure.agent.chatbot.stream.wording import rename_reference_numbers

SAMPLES = (
    "배포는 민수 님이 맡기로 했습니다[N2].",
    "두 근거가 있습니다 [N2][K7].\n다음 줄입니다[P1, E5].",
    "닫히지 않은 표식 [N3",
    "링크는 [설명](https://example.com) 그대로 둡니다[N1].",
    "- [x] 체크박스는 그대로입니다\n- [ ] 이것도요",
    "```\ncode [N1]\n```",
    "[N 뒤에 한글이 옵니다",
    "   \n\n빈 줄 사이[R12].  \n",
    "[X1] 은 표식이 아닙니다",
    "쉼표 앞에 공백이 있는 표식[P12 , R4].",
    "숫자가 긴 표식[N1, N2, N3, N4, N5, N6, N7, N8, N9].",
)


def _streamed(pieces: list[str]) -> str:
    stripper = MarkStripper()
    return "".join(stripper.feed(piece) for piece in pieces) + stripper.flush()


@pytest.mark.parametrize("text", SAMPLES)
def test_두_조각으로_어디서_갈라도_한꺼번에_걷은_것과_같다(text: str) -> None:
    split = [_streamed([text[:at], text[at:]]) for at in range(len(text) + 1)]
    assert set(split) == {strip_marks(text)}


@pytest.mark.parametrize("text", SAMPLES)
def test_한_글자씩_흘려도_한꺼번에_걷은_것과_같다(text: str) -> None:
    assert _streamed(list(text)) == strip_marks(text)


def test_표식과_앞_공백을_걷는다() -> None:
    assert strip_marks("맡기로 했습니다 [N2].") == "맡기로 했습니다."


def test_이어_붙인_표식을_다_걷는다() -> None:
    assert strip_marks("했습니다[N2][K7].") == "했습니다."


def test_쉼표_모양도_걷는다() -> None:
    assert strip_marks("했습니다[N2, K7].") == "했습니다."


def test_줄_앞의_표식이_줄바꿈을_먹지_않는다() -> None:
    assert strip_marks("첫 줄\n[N1] 둘째 줄") == "첫 줄\n 둘째 줄"


def test_마크다운_링크는_그대로다() -> None:
    assert strip_marks("[설명](https://x.io)") == "[설명](https://x.io)"


def test_체크박스는_그대로다() -> None:
    assert strip_marks("- [x] 끝") == "- [x] 끝"


def test_닫히지_않은_표식은_그대로다() -> None:
    assert strip_marks("근거는 [N3") == "근거는 [N3"


def test_코드_블록_안의_표식도_걷는다() -> None:
    """표식 모양은 어디서든 걷습니다. 붙여 넣은 글의 `[N1]` 이 사라지는 것은 받아들인 손실입니다."""
    assert strip_marks("```\na[N1]\n```") == "```\na\n```"


def test_상한보다_긴_표식은_그대로다() -> None:
    """붙잡아 두는 길이에 상한이 있어서, 그보다 긴 것은 스트림이 흘립니다. 한꺼번에 걷기도 맞춥니다."""
    long = "[" + ", ".join(f"N{n}" for n in range(1, 12)) + "]"
    assert strip_marks(long) == long


def test_스트림은_표식이_될_수_없는_글자를_바로_흘린다() -> None:
    """첫 글자 지연을 늘리지 않으려고, 붙잡는 것은 표식이 될 수 있는 꼬리뿐입니다."""
    assert MarkStripper().feed("[설") == "[설"


def test_스트림은_표식이_될_수_있는_꼬리를_붙잡는다() -> None:
    assert MarkStripper().feed("했습니다 [N") == "했습니다"


def test_줄마다_표식을_읽는다() -> None:
    assert claims_of("가[N1][K2].\n\n나.\n다[N3, P1].") == (("N1", "K2"), (), ("N3", "P1"))


def test_표식만_있는_줄은_주장이_아니다() -> None:
    """걷어낸 뒤 비는 줄은 사용자에게 안 보이는 줄입니다."""
    assert claims_of("가.\n[N1]") == ((),)


def test_표식이_아닌_대괄호는_읽지_않는다() -> None:
    assert claims_of("[X1] 입니다.") == ((),)


def test_명제_표식도_걷는다() -> None:
    """지도의 명제 번호(`D3`)를 인용하면 그것도 사용자에게 안 보여야 합니다."""
    assert strip_marks("제출일은 11월 17일입니다[D3].") == "제출일은 11월 17일입니다."


def test_도구를_부른_응답의_계획_문장은_답에_넣지_않습니다() -> None:
    """계획 문장은 단계 줄로만 보입니다. 인용 대조도 사용자가 본 답만 셉니다."""
    call = {"name": "meeting_summary", "id": "c1", "args": {}}
    messages: list[AnyMessage] = [
        HumanMessage("제출일이 언제예요?"),
        AIMessage("제출일을 찾아보겠습니다.", tool_calls=[call]),
        AIMessage(""),
        AIMessage("제출은 11월 17일입니다[N2]."),
    ]

    assert cited_answer(messages) == "제출은 11월 17일입니다[N2]."


def _renaming() -> Callable[[str], str]:
    """N1 만 이름이 있는 번호표로 맨 번호를 바꿉니다. 스트림과 저장용 답이 같은 함수를 씁니다."""
    references = ChatReferences()
    references.named(references.notes.label_of("0NOTE1"), "출시 회의")
    references.notes.label_of("0NOTE2")
    return lambda text: rename_reference_numbers(text, references)


RENAMED_SAMPLES = (
    "N1에서 정했습니다.",
    "결론은 N1 회의입니다",
    "끝에 번호가 옵니다 N1",
    "N12 는 표에 없습니다",
    "N2 와 N1 근거[N1] 입니다.",
    "근거 [N1, N2] 와 N1.",
    "N95 마스크와 E2E 테스트",
)


def _renamed_stream(pieces: list[str]) -> str:
    stripper = MarkStripper(_renaming())
    return "".join(stripper.feed(piece) for piece in pieces) + stripper.flush()


@pytest.mark.parametrize("text", RENAMED_SAMPLES)
def test_맨_번호도_두_조각으로_어디서_갈라도_한꺼번에_바꾼_것과_같다(text: str) -> None:
    """흘린 답과 저장한 답(`TURN_CONTENT`)이 같아야 합니다. 저장 쪽은 한꺼번에 걷고 바꿉니다."""
    split = {_renamed_stream([text[:at], text[at:]]) for at in range(len(text) + 1)}
    assert split == {_renaming()(strip_marks(text))}


@pytest.mark.parametrize("text", RENAMED_SAMPLES)
def test_맨_번호도_한_글자씩_흘려도_한꺼번에_바꾼_것과_같다(text: str) -> None:
    assert _renamed_stream(list(text)) == _renaming()(strip_marks(text))


@pytest.mark.xfail(
    reason="이미 흘린 글자를 기억하지 않아, 영문·숫자 뒤에 붙은 번호를 다음 조각에서 맨 번호로 읽습니다",
    strict=True,
)
def test_영문_뒤에_붙은_번호는_조각이_갈려도_바꾸지_않는다() -> None:
    """한꺼번에 바꾸면 「IDN1」 은 번호가 아닙니다. 「ID」 를 먼저 흘린 뒤 「N1」 이 와도 같아야 합니다."""
    assert _renamed_stream(["ID", "N1"]) == _renaming()(strip_marks("IDN1"))
