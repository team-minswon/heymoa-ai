"""안건 해석 뒤의 표현 정책과 단위 실패 분류를 담습니다."""

import re

from heymoa.application.dto.meeting_analysis.agenda import UnitFailure
from heymoa.application.policies.meeting_analysis import MeetingInputTooLargeError

__all__ = ["SummaryReferenceError", "display_text", "to_unit_failure"]

_PLACEHOLDER_SUBJECT = re.compile(
    r"(?<![가-힣])(?:발화자|화자|상대방|참석자)(?:께서|이|가|은|는|도)?\s+"
)
_INTERNAL_TERMS = {"묶음": "안건", "명제": "논의"}
"""받침이 같은 말로 바꿔 뒤따르는 조사가 그대로 맞게 합니다."""


class SummaryReferenceError(ValueError):
    """모델 출력이 그 호출 입력에 없는 명제 번호를 가리켰습니다."""


def to_unit_failure(error: Exception) -> UnitFailure:
    """단위를 대체 결과로 채우게 한 예외를 사유로 옮깁니다."""
    if isinstance(error, TimeoutError):
        return UnitFailure.TIMEOUT
    if isinstance(error, MeetingInputTooLargeError):
        return UnitFailure.INPUT_TOO_LARGE
    if isinstance(error, SummaryReferenceError):
        return UnitFailure.REFERENCE_OUT_OF_RANGE
    if isinstance(error, ValueError):
        return UnitFailure.INVALID_OUTPUT
    return UnitFailure.FAILED


def display_text(text: str) -> str:
    """사용자에게 보이는 글에서 대체 주어를 지우고 내부 용어를 사용자 말로 바꿉니다."""
    shown = _PLACEHOLDER_SUBJECT.sub("", text)
    for term, word in _INTERNAL_TERMS.items():
        shown = shown.replace(term, word)
    return " ".join(shown.split())
