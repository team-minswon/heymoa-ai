"""턴이 성립하는 조건.

**여기가 막지 못하면 그래프 한가운데서 터집니다.** 그때는 이미 SSE가 열려 있습니다.
"""

from datetime import datetime

import pytest

from heymoa.domain.entities.chat import MAX_SCOPE_ITEMS, ChatTurn
from heymoa.domain.value_objects.chat.note_state import NoteState


def _turn(**overrides: object) -> ChatTurn:
    return ChatTurn(
        **{
            "chat_id": "c1",
            "message": "질문",
            "workspace_id": "w1",
            **overrides,
        }  # type: ignore[arg-type]
    )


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


def test_빈_범위는_정상이다() -> None:
    """붙인 것이 없으면 **워크스페이스 전체가 범위**입니다. 예전 `scope=workspace`와 같습니다."""
    assert _turn().scoped is False


@pytest.mark.parametrize("field", ["note_ids", "project_ids"])
def test_범위가_붙으면_scoped다(field: str) -> None:
    assert _turn(**{field: ("0NOTE00000001",)}).scoped is True


@pytest.mark.parametrize("field", ["note_ids", "project_ids"])
def test_범위_상한을_넘기면_거절한다(field: str) -> None:
    """회의록마다 내부 조회를 한 번씩 하고 그 요약이 컨텍스트 예산을 먹습니다.

    server도 같은 값으로 막지만 여기서도 봅니다 — 경계 검사를 남에게 맡기지 않습니다.
    """
    too_many = tuple(f"0NOTE{index:08d}" for index in range(MAX_SCOPE_ITEMS + 1))

    with pytest.raises(ValueError, match=field):
        _turn(**{field: too_many})


def test_범위_밖_노트의_상태는_만들_수_없다() -> None:
    """범위와 상태가 어긋난 턴이 있으면 profile 판정이 범위 밖 노트로 갈립니다."""
    with pytest.raises(ValueError, match="범위 밖"):
        ChatTurn(
            chat_id="c",
            message="m",
            workspace_id="w",
            note_ids=("n1",),
            note_states=(NoteState("n2", "ENDED", "REVIEWABLE"),),
        )


def test_시간대_없는_시작_시각은_만들_수_없다() -> None:
    with pytest.raises(ValueError, match="시간대"):
        ChatTurn(chat_id="c", message="m", workspace_id="w", requested_at=datetime(2026, 10, 6))
