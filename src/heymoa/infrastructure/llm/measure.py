import tiktoken

from heymoa.application.interfaces.transcript_search import TextMeasure

__all__ = ["TiktokenMeasure"]


class TiktokenMeasure(TextMeasure):
    """임베딩 모델의 인코더로 셉니다. 글자 수로 세면 언어마다 어긋납니다."""

    def __init__(self, model: str) -> None:
        # 인코더 생성이 비싸서 여기서 한 번 만듭니다.
        self._encoding = tiktoken.encoding_for_model(_vendor_name(model))

    def size_of(self, text: str) -> int:
        # 전사에 `<|endoftext|>` 같은 리터럴이 섞여도 세기만 합니다. 거부하면 그 회의의
        # 색인이 통째로 죽고, 임베딩 사용량은 0으로 찍힙니다.
        return len(self._encoding.encode(text, disallowed_special=()))


def _vendor_name(slug: str) -> str:
    """게이트웨이 slug 의 앞은 provider 소유자입니다. 인코더는 뒤의 vendor 이름만 압니다."""
    return slug.rsplit("/", 1)[-1]
