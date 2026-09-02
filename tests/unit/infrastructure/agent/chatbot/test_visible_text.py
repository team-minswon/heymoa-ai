"""`content`에서 사용자에게 보일 텍스트만 뽑습니다.

답이 블록 목록으로 옵니다. 텍스트만 골라내지 않으면 추론이 화면에 나가거나, 답이 빈 채로
턴이 성공으로 끝납니다.
"""

from heymoa.infrastructure.agent.chatbot.visible_text import to_visible_text


def test_문자열은_그대로_낸다() -> None:
    assert to_visible_text("답입니다") == "답입니다"


def test_텍스트_블록을_이어_붙인다() -> None:
    assert (
        to_visible_text([{"type": "text", "text": "앞"}, {"type": "text", "text": "뒤"}]) == "앞뒤"
    )


def test_추론_블록은_안_싣는다() -> None:
    """추론은 사용자에게 보일 것이 아닙니다."""
    content = [{"type": "reasoning", "text": "속으로"}, {"type": "text", "text": "겉으로"}]

    assert to_visible_text(content) == "겉으로"


def test_문자열_조각도_받는다() -> None:
    """목록에 날 문자열이 섞여 오는 provider가 있습니다."""
    assert to_visible_text(["앞", {"type": "text", "text": "뒤"}]) == "앞뒤"


def test_모르는_모양은_빈_문자열이다() -> None:
    """`None`이나 dict가 와도 터지지 않습니다. 그 자리는 답이 없는 것입니다."""
    assert to_visible_text(None) == ""


def test_bytes는_텍스트가_아니다() -> None:
    """`bytes`도 열이라 열 판정을 넓히면 여기로 새어 들어옵니다."""
    assert to_visible_text(b"\x80\x81") == ""


def test_비어_있는_텍스트_블록은_아무것도_안_낸다() -> None:
    """자리만 잡아 둔 블록을 `text: null`로 보내는 provider가 있습니다.

    문자열로 찍으면 `None`이 화면에 나가고, 답이 안 빈 것으로 보여 턴은 성공으로 끝납니다.
    """
    assert to_visible_text([{"type": "text", "text": None}]) == ""
