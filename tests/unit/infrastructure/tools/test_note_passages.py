"""회의 하나 안에서 질의에 맞는 대목을 찾는가. 첫 구현은 프로세스 안 어휘 검색입니다."""

from heymoa.application.dto.notes import (
    MeetingStatus,
    NoteSnapshot,
    Passage,
    PassageBudget,
    SpokenLine,
)
from heymoa.infrastructure.tools.note_passages import LexicalNotePassages

FILLER = "다음 주 일정은 그대로 갑니다."
EARLY = "앱 스토어 제출은 11월 3일로 하겠습니다."
LATE = "아까 말한 11월 3일은 취소할게요. 제출은 11월 17일로 다시 잡겠습니다."
BUDGET = PassageBudget(hits=4, around=1, chars=4000)


def _meeting(*texts: str) -> NoteSnapshot:
    lines = tuple(
        SpokenLine(text, start_ms=at * 1000, speaker="서연") for at, text in enumerate(texts)
    )
    return NoteSnapshot("n1", "출시 회의", MeetingStatus.ENDED, lines)


def _reversal() -> NoteSnapshot:
    return _meeting(*[FILLER] * 5, EARLY, *[FILLER] * 30, LATE, *[FILLER] * 5)


def _texts(passages: list[Passage]) -> list[str]:
    return [line.text for passage in passages for line in passage.lines]


async def test_같은_대상에_대한_말을_둘_다_시간순으로_돌려준다() -> None:
    """번복이 보여야 나중 값을 고릅니다. 하나만 돌려주면 옛 값을 지금 값으로 단정합니다."""
    found = await LexicalNotePassages().find_passages(_reversal(), "제출일", BUDGET)

    assert [text for text in _texts(found) if text != FILLER] == [EARLY, LATE]


async def test_대목은_찾은_줄의_앞뒤를_같이_싣는다() -> None:
    found = await LexicalNotePassages().find_passages(_reversal(), "제출일", BUDGET)

    assert [len(passage.lines) for passage in found] == [3, 3]


async def test_맞는_줄이_없으면_빈_목록이다() -> None:
    assert await LexicalNotePassages().find_passages(_reversal(), "다크 모드", BUDGET) == []


async def test_대목의_글자_합이_상한을_넘지_않는다() -> None:
    long = "제출 " + "가" * 300
    meeting = _meeting(*[long, FILLER] * 10)

    found = await LexicalNotePassages().find_passages(
        meeting, "제출", PassageBudget(hits=10, around=0, chars=700)
    )

    assert sum(len(text) for text in _texts(found)) <= 700


async def test_이어진_대목은_하나로_합친다() -> None:
    meeting = _meeting(FILLER, "제출 얘기", "제출 날짜", FILLER, FILLER)

    found = await LexicalNotePassages().find_passages(meeting, "제출", BUDGET)

    assert len(found) == 1
