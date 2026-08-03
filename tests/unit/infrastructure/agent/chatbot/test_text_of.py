"""`content`에서 사용자에게 보일 텍스트만 뽑습니다.

지금은 `ChatLiteLLM`이 `content`를 문자열로 정규화해서 블록 목록이 안 옵니다.
Responses API로 옮기면 옵니다 (APP-353). 그때 답이 빈 채로 턴이 성공하지 않게 합니다.
"""

import pytest

from heymoa.infrastructure.agent.text import text_of


def test_문자열은_그대로_낸다() -> None:
    assert text_of("답입니다") == "답입니다"


def test_텍스트_블록을_이어_붙인다() -> None:
    assert text_of([{"type": "text", "text": "앞"}, {"type": "text", "text": "뒤"}]) == "앞뒤"


def test_추론_블록은_안_싣는다() -> None:
    """추론은 사용자에게 보일 것이 아닙니다."""
    content = [{"type": "reasoning", "text": "속으로"}, {"type": "text", "text": "겉으로"}]

    assert text_of(content) == "겉으로"


def test_문자열_조각도_받는다() -> None:
    """목록에 날 문자열이 섞여 오는 provider가 있습니다."""
    assert text_of(["앞", {"type": "text", "text": "뒤"}]) == "앞뒤"


def test_모르는_모양은_빈_문자열이다() -> None:
    """`None`이나 dict가 와도 터지지 않습니다. 그 자리는 답이 없는 것입니다."""
    assert text_of(None) == ""


def test_bytes는_텍스트가_아니다() -> None:
    """`bytes`도 열이라 열 판정을 넓히면 여기로 새어 들어옵니다."""
    assert text_of(b"\x80\x81") == ""


@pytest.mark.xfail(reason="`text`가 문자열이 아니면 그 값을 문자열로 찍습니다", strict=True)
def test_비어_있는_텍스트_블록은_아무것도_안_낸다() -> None:
    """**`"None"`이 화면에 그대로 나갑니다.**

    자리만 잡아 둔 블록을 `text: null`로 보내는 provider가 있고, 그 값이 답에
    붙으면 턴은 성공으로 끝나면서 사용자는 `None`을 읽습니다.
    """
    assert text_of([{"type": "text", "text": None}]) == ""
