"""답의 인용 표식 `[N3]` 을 걷어내고 읽습니다.

**스트림으로 걷은 것과 한꺼번에 걷은 것이 같아야 합니다.** 흘린 델타를 이은 것이 곧
`TurnFinished.content` 라는 불변식이 여기에 걸려 있고, 조각이 어디서 갈리든 같아야 합니다.
"""

import pytest

from heymoa.infrastructure.agent.chatbot.citation_marks import MarkStripper, claims_of, strip_marks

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
    "괄호 안에 공백이 있는 표식[ D1].\n양쪽에도[ N2 ,K3 ].",
    "출발점인 [K1]에서 나가 [K1] → [K2] → [K3] → [K1]\n\n출발점인 [K1]로 돌아옵니다. [K1][K2][K3]",
    "[K4] 배포 연기 → [K3] 동시 자동화로 바뀌었습니다 [K4].",
    "1단계: [K1] → [K2] — 다시 언급합니다 [R1]",
    "끝에 공백이 붙은 표식 [N1] ",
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


def test_괄호_안_앞뒤_공백이_있어도_걷는다() -> None:
    """`[ D1]` 이 사용자에게 그대로 나간 실패입니다(long-reversal-annual-discount)."""
    assert strip_marks("처음 안은 15%였습니다[ D1 ].") == "처음 안은 15%였습니다."


def test_괄호_안_공백이_있는_표식도_줄의_근거로_읽는다() -> None:
    assert claims_of("가[ N1 , K2 ].") == (("N1", "K2"),)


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


def test_조사가_붙은_번호는_남긴다() -> None:
    """번호를 명사로 쓴 자리입니다. 걷으면 「출발점인에서」 처럼 내용이 사라집니다(cycle-triangle)."""
    assert strip_marks("출발점인 [K1]에서 나갑니다.") == "출발점인 [K1]에서 나갑니다."


def test_화살표로_이은_번호는_남긴다() -> None:
    """걷으면 「→ → →」 만 남습니다(cycle-triangle)."""
    assert strip_marks("[K1] → [K2] → [K3] → [K1]\n") == "[K1] → [K2] → [K3] → [K1]\n"


def test_화살표_옆이라도_내용이_이어지면_걷는다() -> None:
    """사슬 렌더가 번호 옆에 내용을 붙이므로, 그 꼴을 옮긴 답은 표식만 걷어도 읽힙니다."""
    assert strip_marks("[K4] 배포 연기 → [K3] 동시 자동화.") == " 배포 연기 → 동시 자동화."


def test_cycle_triangle_답은_번호를_잃지_않는다() -> None:
    """e039 의 실패 답입니다. 「출발점인에서 … → → →」 로 나갔습니다."""
    cited = (
        "출발점인 [K1]에서 나갑니다.\n\n[K1] → [K2] → [K3] → [K1]\n\n"
        "출발점인 [K1]로 돌아옵니다. [K1][K2][K3]"
    )
    assert strip_marks(cited) == (
        "출발점인 [K1]에서 나갑니다.\n\n[K1] → [K2] → [K3] → [K1]\n\n출발점인 [K1]로 돌아옵니다."
    )


def test_문장_끝_근거_표식은_화살표_답에서도_걷는다() -> None:
    assert strip_marks("[K1] → [K2] 순서입니다 [R1].") == "[K1] → [K2] 순서입니다."


def test_스트림_끝에_붙잡은_표식은_flush_가_걷는다() -> None:
    stripper = MarkStripper()
    assert stripper.feed("했습니다 [N2]") + stripper.flush() == "했습니다"


def test_명제_표식도_걷는다() -> None:
    """지도의 명제 번호(`D3`)를 인용하면 그것도 사용자에게 안 보여야 합니다."""
    assert strip_marks("제출일은 11월 17일입니다[D3].") == "제출일은 11월 17일입니다."
