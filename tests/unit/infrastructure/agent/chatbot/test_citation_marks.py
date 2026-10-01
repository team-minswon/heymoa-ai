"""답의 인용 표식 `[N3]` 을 걷어내고 읽습니다."""

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage

from heymoa.infrastructure.agent.chatbot.citation_marks import (
    cited_answer,
    claims_of,
    strip_marks,
)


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
    long = "[" + ", ".join(f"N{n}" for n in range(1, 12)) + "]"
    assert strip_marks(long) == long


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
