"""턴이 성립하는 조건과, 어떤 대화에 어떤 역할이 걸리나.

**여기가 막지 못하면 그래프 한가운데서 터집니다.** `note_id`가 없는 note scope 대화는
컨텍스트 조회에서 `None`을 URL에 끼우고, 그때는 이미 SSE가 열려 있습니다.
"""

import pytest

from heymoa.domain.entities.chat import ChatKind, ChatScope, ChatTurn, ProfileMatch


def _turn(**overrides: object) -> ChatTurn:
    return ChatTurn(
        **{
            "chat_id": "c1",
            "message": "질문",
            "scope": ChatScope.WORKSPACE,
            "workspace_id": "w1",
            **overrides,
        }  # type: ignore[arg-type]
    )


def test_성립하는_턴은_그대로_만들어진다() -> None:
    assert _turn().chat_id == "c1"


@pytest.mark.parametrize("blank", ["", "   ", "\n"])
def test_빈_메시지로는_턴을_안_만든다(blank: str) -> None:
    """공백뿐인 메시지로 모델을 부르면 답이 아무 근거 없이 나옵니다."""
    with pytest.raises(ValueError, match="빈 메시지"):
        _turn(message=blank)


def test_chat_id가_없으면_거절한다() -> None:
    """checkpoint의 thread 키입니다. 비면 모든 대화가 한 스레드로 섞입니다."""
    with pytest.raises(ValueError, match="chat_id"):
        _turn(chat_id="")


def test_workspace_id가_없으면_거절한다() -> None:
    with pytest.raises(ValueError, match="workspace_id"):
        _turn(workspace_id="")


def test_note_대화는_note_id를_요구한다() -> None:
    """없으면 컨텍스트 조회가 `None`을 URL에 끼웁니다. 그때는 SSE가 이미 열려 있습니다."""
    with pytest.raises(ValueError, match="note_id"):
        _turn(scope=ChatScope.NOTE)


def test_workspace_대화는_note_id가_없어도_된다() -> None:
    assert _turn(scope=ChatScope.WORKSPACE).note_id is None


def test_기본_종류는_개인_챗봇이다() -> None:
    """공유 챗봇은 명시해야 합니다. 잘못 기본이 되면 개인 대화가 남에게 보입니다."""
    assert _turn().chat_kind is ChatKind.PERSONAL


NOTE_SHARED = _turn(scope=ChatScope.NOTE, note_id="n1", chat_kind=ChatKind.SHARED)


def test_조건을_비우면_아무_대화나_걸린다() -> None:
    assert ProfileMatch().matches(NOTE_SHARED)


def test_한_축만_적으면_그_축만_따진다() -> None:
    assert ProfileMatch(scope=ChatScope.NOTE).matches(NOTE_SHARED)


def test_적어_둔_축이_다르면_안_걸린다() -> None:
    assert not ProfileMatch(kind=ChatKind.PERSONAL).matches(NOTE_SHARED)


def test_값이_문자열로_와도_걸린다() -> None:
    """**`is`로 비교하면 여기서 조용히 어긋납니다.**

    `StrEnum`이라 같은 값이 문자열로 들어올 수 있습니다. 그러면 아무 역할도 안 걸려서
    노트 대화가 워크스페이스 역할로 떨어지고, 모델은 노트 본문 대신 빈 목록을 받아
    "노트가 없습니다"라고 답합니다. eval을 실제 모델로 돌리고서야 드러났습니다.
    """
    plain = _turn(scope="note", note_id="n1", chat_kind="shared")

    assert ProfileMatch(scope=ChatScope.NOTE, kind=ChatKind.SHARED).matches(plain)


@pytest.mark.parametrize(
    ("match", "count"),
    [
        (ProfileMatch(), 0),
        (ProfileMatch(scope=ChatScope.NOTE), 1),
        (ProfileMatch(scope=ChatScope.NOTE, kind=ChatKind.SHARED), 2),
    ],
)
def test_구체성은_적어_둔_조건의_수다(match: ProfileMatch, count: int) -> None:
    """겹칠 때 이기는 쪽을 정하는 값입니다. 축이 늘어도 세는 방법은 같습니다."""
    assert match.specificity == count
