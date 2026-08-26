from heymoa.infrastructure.llm.measure import TiktokenMeasure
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


def test_special_token_모양도_일반_문자열로_셉니다() -> None:
    codec = TiktokenCodec()

    assert codec.size_of("<|endoftext|>") > 0


def test_색인용_측정기도_special_token_모양을_거부하지_않습니다() -> None:
    """**쌍둥이인데 한쪽만 고쳐져 있었습니다.**

    이것은 청킹에도 쓰입니다 — 거부하면 그 회의의 색인이 통째로 죽습니다.
    """
    assert TiktokenMeasure("text-embedding-3-small").size_of("<|endoftext|>") > 0


def test_special_token_모양이_포함된_suffix도_예산에_맞춥니다() -> None:
    codec = TiktokenCodec()
    text = "앞부분 <|endoftext|> 뒷부분"

    suffix, offset = codec.longest_suffix(text, 3)

    assert text[offset:] == suffix
    assert codec.size_of(suffix) <= 3
