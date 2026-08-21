import tiktoken

from heymoa.application.interfaces.live.tokenizer import TokenCodec

__all__ = ["TiktokenCodec"]


class TiktokenCodec(TokenCodec):
    def __init__(self, encoding_name: str = "o200k_base") -> None:
        self._encoding = tiktoken.get_encoding(encoding_name)

    @property
    def version(self) -> str:
        return f"tiktoken:{tiktoken.__version__}:{self._encoding.name}"

    def size_of(self, text: str) -> int:
        return len(self._encoding.encode(text))

    def longest_suffix(self, text: str, limit: int) -> tuple[str, int]:
        if limit <= 0:
            return "", len(text)
        for start in range(len(text) + 1):
            suffix = text[start:]
            if self.size_of(suffix) <= limit:
                return suffix, start
        return "", len(text)
