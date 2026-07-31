"""무엇을 읽어 근거로 삼나. 텍스트 모양은 `rendering`이 정하고 그쪽에서 봅니다.

여기서 보는 것은 **어느 창구에 무엇을 묻는가**와 **검색에서 무엇을 빼는가**입니다.
"""

import pytest

from heymoa.domain.entities.chat import ChatScope
from heymoa.application.policies.chat import ContextKind
from heymoa.infrastructure.agent.context.retrievers import for_kind
from tests.doubles.ports import Sources
from tests.factories.chat import NOTE_ID, WORKSPACE_ID, context, turn
from tests.factories.notes import SPOKEN, snapshot, workspace


def _context(sources: Sources, scope: ChatScope = ChatScope.NOTE) -> object:
    from dataclasses import replace

    return replace(context(), sources=sources, turn=turn(scope=scope))


async def test_노트_근거는_그_노트를_통째로_읽는다() -> None:
    sources = Sources(note=snapshot(NOTE_ID))

    block = await for_kind(ContextKind.WHOLE_NOTE).block(_context(sources))  # type: ignore[arg-type]

    assert SPOKEN in block


async def test_노트_근거는_턴의_노트를_묻는다() -> None:
    sources = Sources(note=snapshot(NOTE_ID))

    await for_kind(ContextKind.WHOLE_NOTE).block(_context(sources))  # type: ignore[arg-type]

    assert sources.asked == [NOTE_ID]


async def test_노트가_없으면_근거를_못_만든다() -> None:
    """`scope=note`인데 `note_id`가 없는 요청은 여기 오기 전에 막혀야 합니다."""
    ctx = _context(Sources(note=snapshot()), ChatScope.WORKSPACE)
    from dataclasses import replace

    with pytest.raises(ValueError, match="note_id"):
        await for_kind(ContextKind.WHOLE_NOTE).block(replace(ctx, turn=turn(note_id=None)))  # type: ignore[arg-type,attr-defined]


def test_통째로_읽은_노트는_검색에서_뺀다() -> None:
    """**이미 들고 있는 것을 또 찾으면 근거가 두 벌이 됩니다.**

    도구 인자로 두면 모델이 뒤집을 수 있어서 실행 맥락으로 갑니다.
    """
    assert for_kind(ContextKind.WHOLE_NOTE).excluded_note(turn(scope=ChatScope.NOTE)) == NOTE_ID


async def test_목록_근거는_워크스페이스를_묻는다() -> None:
    sources = Sources(notes=workspace())

    await for_kind(ContextKind.NOTE_INDEX).block(_context(sources, ChatScope.WORKSPACE))  # type: ignore[arg-type]

    assert sources.asked == [WORKSPACE_ID]


async def test_목록_근거에_노트_id가_들어간다() -> None:
    """본문은 도구가 필요할 때 읽습니다. 목록에는 무엇을 읽을지 고를 값이 있어야 합니다."""
    block = await for_kind(ContextKind.NOTE_INDEX).block(_context(Sources(notes=workspace()), ChatScope.WORKSPACE))  # type: ignore[arg-type]

    assert "0NOTE00000001" in block


def test_목록만_들면_뺄_노트가_없다() -> None:
    """목록뿐이라 검색이 주력입니다."""
    assert for_kind(ContextKind.NOTE_INDEX).excluded_note(turn(scope=ChatScope.WORKSPACE)) is None


def test_근거_방식마다_리트리버가_하나씩_있다() -> None:
    """**profile이 `context:` 한 줄로 고릅니다.** 짝이 없으면 그 역할의 첫 요청에서 `KeyError`입니다."""
    assert all(for_kind(kind) is not None for kind in ContextKind)
