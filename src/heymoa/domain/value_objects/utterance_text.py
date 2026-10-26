"""발화 문장 자체만 보고 참인 규칙입니다."""

import re

__all__ = ["is_question"]

_KOREAN_QUESTION = re.compile(r"(\?|까요|나요|습니까|ㄹ까|을까|일까|인가요|인지|어때|어떨까)\s*$")
"""한국어 물음의 끝입니다. APP-600 필터 실험(`filter_probe.py`)과 같은 식입니다."""

_AUXILIARY = (
    r"(?:do|does|did|is|are|was|were|am|can|could|should|would|will|shall|may|might|must|have|has|had"
    r"|can't|won't|shan't)"
)
_ENGLISH_QUESTION = re.compile(
    rf"^(?:(?:what|why|how|when|where|who|which)\s+{_AUXILIARY}\b"
    r"|(?:what|how|where|who)'s\b"
    rf"|(?:how|what)\s+about\b"
    rf"|(?!do\s+(?:it|this|that)\b){_AUXILIARY}(?:n't)?\s+"
    r"(?:i|we|you|they|he|she|it|this|that|these|those|there|anyone|everyone|someone)\b)",
    re.IGNORECASE,
)
"""물음표 없이 받아 적힌 영어 물음의 머리입니다. 조동사가 주어 앞에 오는 도치와, 조동사가 따르는 의문사만
봅니다. 「What we decided is …」 같은 평서문과 「Do it by Friday」 같은 명령문은 물음이 아닙니다."""

_QUESTIONS = (_KOREAN_QUESTION, _ENGLISH_QUESTION)
"""두 언어는 문자 체계가 겹치지 않아 표를 함께 적용합니다."""


def is_question(text: str) -> bool:
    shown = text.strip()
    return any(pattern.search(shown) for pattern in _QUESTIONS)
