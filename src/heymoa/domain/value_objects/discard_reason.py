from enum import StrEnum

__all__ = ["DiscardReason"]


class DiscardReason(StrEnum):
    BLANK_TEXT = "blank_text"
    NEGATIVE_OFFSET = "negative_offset"
    REVERSED_SPAN = "reversed_span"
