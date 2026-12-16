from enum import StrEnum

__all__ = ["Language"]


class Language(StrEnum):
    """지시문과 결과물의 언어입니다."""

    KO = "ko"
    EN = "en"
