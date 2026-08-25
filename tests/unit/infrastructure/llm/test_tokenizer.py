from heymoa.infrastructure.llm.tokenizer import TiktokenCodec


class _CountingCodec(TiktokenCodec):
    def __init__(self, max_calls: int) -> None:
        super().__init__()
        self.calls = 0
        self._max_calls = max_calls

    def size_of(self, text: str) -> int:
        self.calls += 1
        if self.calls > self._max_calls:
            raise AssertionError("suffix 탐색이 bounded tokenization 횟수를 넘었습니다")
        return super().size_of(text)


def test_longest_suffix는_token_count가_비단조여도_가장_긴_suffix를_고른다() -> None:
    codec = TiktokenCodec()

    suffix, offset = codec.longest_suffix("HW TegR", 2)

    assert suffix == " TegR"
    assert offset == 2
    assert codec.size_of(suffix) == 2


def test_longest_suffix는_20000자도_bounded_tokenization으로_찾는다() -> None:
    codec = _CountingCodec(max_calls=200)

    suffix, offset = codec.longest_suffix("가" * 20_000, 300)

    assert suffix == "가" * 300
    assert offset == 19_700
    assert codec.calls <= 200
