"""첫 질문·답으로 채팅 제목 하나를 짓습니다(APP-1430).

모델에게 형식을 지시하지만 지키리라 믿지 않고 여기서 한 번 더 다듬습니다. 다듬고 남은 것이 없으면
빈 제목을 내지 않고 실패로 올립니다. server 는 그때 임시 제목을 유지합니다.
"""

import re
import unicodedata

from heymoa.application.interfaces.chat_title import ChatTitleModel, ChatTitleModelError
from heymoa.domain.exceptions import TitleUnavailableError

__all__ = [
    "ENGLISH_TITLE_WORDS",
    "KOREAN_TITLE_CHARS",
    "ChatTitleService",
    "clean_title",
    "is_english",
]

KOREAN_TITLE_CHARS = 20
ENGLISH_TITLE_WORDS = 6

_HANGUL = re.compile(r"[가-힣ㄱ-ㅎㅏ-ㅣ]")
_LATIN = re.compile(r"[A-Za-z]")
_PREFIX = re.compile(r"^\s*(?:채팅\s*)?(?:제목|title)\s*[:：]\s*", re.IGNORECASE)
_DROPPED = frozenset("\"'`“”‘’„«»「」『』【】〈〉《》*#")
_TRAILING = ".。,·…!?！？~ "
_JOINERS = frozenset({"‍", "️", "︎", "⃣"})


class ChatTitleService:
    def __init__(self, model: ChatTitleModel) -> None:
        self._model = model

    async def title(self, question: str, answer: str) -> str:
        try:
            raw = await self._model.draft(question, answer)
        except ChatTitleModelError as error:
            raise TitleUnavailableError("모델이 제목을 내지 못했습니다") from error
        title = clean_title(raw, english=is_english(question))
        if not title:
            raise TitleUnavailableError("다듬고 나니 제목이 비었습니다")
        return title


def is_english(question: str) -> bool:
    """한글이 하나도 없고 라틴 글자가 있으면 영어 질문으로 봅니다."""
    return not _HANGUL.search(question) and bool(_LATIN.search(question))


def clean_title(raw: str, *, english: bool) -> str:
    """첫 줄만 쓰고 접두어·따옴표·이모지·끝 문장부호를 지운 뒤 길이 상한으로 자릅니다.

    글자나 숫자가 하나도 안 남으면 빈 문자열입니다.
    """
    line = next((part for part in raw.splitlines() if part.strip()), "")
    line = _PREFIX.sub("", line)
    line = "".join(char for char in line if char not in _DROPPED and not _is_emoji(char))
    line = " ".join(line.split())
    if english:
        line = " ".join(line.split()[:ENGLISH_TITLE_WORDS])
    else:
        line = _cut_korean(line)
    line = line.rstrip(_TRAILING).strip()
    return line if any(char.isalnum() for char in line) else ""


def _cut_korean(line: str) -> str:
    """상한을 넘으면 마지막 띄어쓰기에서 자릅니다. 「결정 사항 구」처럼 낱말 중간에서 끊기지 않게 합니다.

    상한 안에 띄어쓰기가 없거나 너무 앞에 있으면(남는 말이 절반도 안 되면) 글자 수로 자릅니다.
    """
    if len(line) <= KOREAN_TITLE_CHARS:
        return line
    head = line[: KOREAN_TITLE_CHARS + 1]
    space = head.rfind(" ")
    return head[:space] if space >= KOREAN_TITLE_CHARS // 2 else line[:KOREAN_TITLE_CHARS]


def _is_emoji(char: str) -> bool:
    """기호 범주(`So`)와 이모지를 잇는 글자, 피부색 수식자입니다."""
    return (
        char in _JOINERS
        or unicodedata.category(char) == "So"
        or "\U0001f3fb" <= char <= "\U0001f3ff"
    )
