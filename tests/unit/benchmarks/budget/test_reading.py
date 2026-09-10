from benchmarks.budget.reading import read_model, read_usage

_SSE = (
    b"event: response.in_progress\n"
    b'data: {"response":{"id":"r1"}}\n\n'
    b"event: response.completed\n"
    b'data: {"response":{"usage":{"input_tokens":120,"output_tokens":30,'
    b'"input_tokens_details":{"cached_tokens":100}}}}\n\n'
    b"data: [DONE]\n\n"
)


def test_스트리밍의_마지막_사건에서_읽는다() -> None:
    usage = read_usage(_SSE)
    assert usage is not None and usage.input_tokens == 120


def test_캐시_읽은_토큰을_따로_센다() -> None:
    usage = read_usage(_SSE)
    assert usage is not None and usage.cache_read_tokens == 100


def test_본문_바로_아래에_있어도_읽는다() -> None:
    usage = read_usage(b'{"usage":{"prompt_tokens":7,"completion_tokens":3}}')
    assert usage is not None and usage.output_tokens == 3


def test_사용량이_없으면_해당_없음이다() -> None:
    assert read_usage(b'{"id":"resp-1"}') is None


def test_본문이_JSON_이_아니어도_안_터진다() -> None:
    assert read_usage(b"not json at all") is None


def test_요청에서_모델을_읽는다() -> None:
    assert read_model(b'{"model":"openai/gpt-5.6-luna","input":"x"}') == "openai/gpt-5.6-luna"


def test_답에_data_가_들어도_JSON_으로_읽는다() -> None:
    """`data:` 가 있나로 가리면 모델이 그 문자열을 답에 실은 날 사용량이 사라집니다."""
    body = b'{"output_text":"see data: below","usage":{"prompt_tokens":9}}'
    usage = read_usage(body)
    assert usage is not None and usage.input_tokens == 9


def test_답에_DONE_이_들어도_사건을_안_버린다() -> None:
    body = (
        b"event: response.completed\n"
        b'data: {"response":{"output_text":"[DONE]","usage":{"input_tokens":5}}}\n\n'
        b"data: [DONE]\n\n"
    )
    usage = read_usage(body)
    assert usage is not None and usage.input_tokens == 5
