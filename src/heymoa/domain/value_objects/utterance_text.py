"""발화 문장 자체만 보고 참인 규칙입니다."""

import re

__all__ = ["is_question"]

_QUESTION_ENDING = re.compile(r"(\?|까요|나요|습니까|ㄹ까|을까|일까|인가요|인지|어때|어떨까)\s*$")
"""한국어 물음의 끝입니다. APP-600 필터 실험(`filter_probe.py`)과 같은 식입니다."""


def is_question(text: str) -> bool:
    return bool(_QUESTION_ENDING.search(text.strip()))
