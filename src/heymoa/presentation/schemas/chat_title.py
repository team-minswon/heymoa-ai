"""채팅 제목 요청·응답의 wire 포맷입니다(APP-1430)."""

from pydantic import Field

from heymoa.presentation.schemas.base import Wire

__all__ = ["QUESTION_MAX_CHARS", "ANSWER_MAX_CHARS", "ChatTitleRequest", "ChatTitleResponse"]

QUESTION_MAX_CHARS = 1000
ANSWER_MAX_CHARS = 1500


class ChatTitleRequest(Wire):
    question: str = Field(
        min_length=1,
        max_length=QUESTION_MAX_CHARS,
        description="범위 칩을 뺀 첫 질문. server 가 상한까지 잘라 보냅니다",
    )
    answer: str = Field(
        default="",
        max_length=ANSWER_MAX_CHARS,
        description="첫 정상 답의 앞부분. 승인 카드·도구만 남은 턴이면 빈 문자열이고 질문만으로 짓습니다",
    )


class ChatTitleResponse(Wire):
    title: str = Field(min_length=1, description="한국어 20자 이내 또는 영어 6단어 이내")
