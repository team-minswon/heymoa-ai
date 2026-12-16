import tiktoken

from heymoa.application.interfaces.search.transcript_search import TextMeasure

__all__ = ["TiktokenMeasure"]


class TiktokenMeasure(TextMeasure):
    """임베딩 모델의 인코더로 토큰 수를 셉니다."""

    def __init__(self, model: str) -> None:
        self._encoding = tiktoken.encoding_for_model(_vendor_name(model))

    def size_of(self, text: str) -> int:
        return len(self._encoding.encode(text, disallowed_special=()))


def _vendor_name(slug: str) -> str:
    """게이트웨이 slug 에서 인코더가 아는 vendor 이름을 꺼냅니다."""
    return slug.rsplit("/", 1)[-1]
