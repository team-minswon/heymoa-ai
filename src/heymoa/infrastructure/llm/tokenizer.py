import tiktoken

from heymoa.application.interfaces.live.tokenizer import TokenCodec

__all__ = ["TiktokenCodec"]


class TiktokenCodec(TokenCodec):
    def __init__(self, encoding_name: str = "o200k_base") -> None:
        self._encoding = tiktoken.get_encoding(encoding_name)
        self._max_token_bytes = max(map(len, self._encoding.token_byte_values()))

    @property
    def version(self) -> str:
        return f"tiktoken:{tiktoken.__version__}:{self._encoding.name}"

    def size_of(self, text: str) -> int:
        return len(self._encoding.encode(text, disallowed_special=()))

    def longest_suffix(self, text: str, limit: int) -> tuple[str, int]:
        if limit <= 0:
            return "", len(text)
        if self.size_of(text) <= limit:
            return text, 0

        low = 0
        high = len(text)
        while low < high:
            middle = (low + high) // 2
            if self.size_of(text[middle:]) <= limit:
                high = middle
            else:
                low = middle + 1

        candidate = low
        boundary = max(0, candidate - self._max_token_bytes)
        for start in range(boundary, candidate):
            if self.size_of(text[start:]) <= limit:
                return text[start:], start
        return text[candidate:], candidate
