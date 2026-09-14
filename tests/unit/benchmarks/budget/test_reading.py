from decimal import Decimal

from benchmarks.budget.reading import read_actual_cost, read_model, read_served, read_usage

_SSE = (
    b"event: response.in_progress\n"
    b'data: {"response":{"id":"r1","usage":{"input_tokens":50,"output_tokens":0}}}\n\n'
    b"event: response.completed\n"
    b'data: {"response":{"usage":{"input_tokens":120,"output_tokens":30,'
    b'"input_tokens_details":{"cached_tokens":100}}}}\n\n'
    b"data: [DONE]\n\n"
)


def test_스트리밍의_마지막_사건에서_읽는다() -> None:
    usage = read_usage(_SSE)
    assert usage is not None and usage.input_tokens == 120


def test_본문_바로_아래에_있어도_읽는다() -> None:
    usage = read_usage(b'{"usage":{"prompt_tokens":7,"completion_tokens":3}}')
    assert usage is not None and usage.output_tokens == 3


def test_사용량이_없으면_해당_없음이다() -> None:
    assert read_usage(b'{"id":"resp-1"}') is None


def test_본문이_JSON_이_아니어도_안_터진다() -> None:
    assert read_usage(b"not json at all") is None


def test_요청에서_모델을_읽는다() -> None:
    assert read_model(b'{"model":"openai/gpt-5.6-luna","input":"x"}') == "openai/gpt-5.6-luna"


def test_모델을_못_읽으면_빈_문자열이다() -> None:
    assert read_model(b"not json") == ""


def test_응답이_밝힌_모델과_provider를_읽는다() -> None:
    body = b'{"model":"openai/gpt-5.6-luna","provider":"OpenAI","usage":{}}'
    assert read_served(body) == ("openai/gpt-5.6-luna", "OpenAI")


def test_스트리밍_응답은_마지막_사건의_모델을_읽는다() -> None:
    body = (
        b'data: {"response":{"model":"openai/early"}}\n\n'
        b'data: {"response":{"model":"openai/gpt-5.6-luna"}}\n\n'
    )
    assert read_served(body) == ("openai/gpt-5.6-luna", "")


def test_다른_사건의_모델과_provider를_섞지_않고_마지막으로_둘_다_실린_쌍을_읽는다() -> None:
    """앞 사건의 provider 와 뒤 사건의 모델을 이으면 실제로 없던 조합이 기록됩니다."""
    body = (
        b'data: {"response":{"model":"openai/model-a","provider":"provider-a"}}\n\n'
        b'data: {"response":{"model":"openai/model-b"}}\n\n'
    )
    assert read_served(body) == ("openai/model-a", "provider-a")


def test_응답에_모델도_provider도_없으면_해당_없음이다() -> None:
    assert read_served(b'{"id":"resp-1"}') is None


def test_답에_data_가_들어도_JSON_으로_읽는다() -> None:
    """`data:` 가 있나로 가리면 모델이 그 문자열을 답에 실은 날 사용량이 사라집니다."""
    body = b'{"output_text":"see data: below","usage":{"prompt_tokens":9}}'
    usage = read_usage(body)
    assert usage is not None and usage.input_tokens == 9


def test_실비를_읽는다() -> None:
    body = b'{"usage":{"input_tokens":1194,"cost":0.00046995}}'
    assert read_actual_cost(body) == Decimal("0.00046995")


def test_스트리밍의_실비는_마지막_사건에서_읽는다() -> None:
    body = (
        b"event: response.in_progress\n"
        b'data: {"response":{"usage":{"input_tokens":2,"cost":0.0005}}}\n\n'
        b"event: response.completed\n"
        b'data: {"response":{"usage":{"input_tokens":5,"cost":0.001}}}\n\n'
    )
    assert read_actual_cost(body) == Decimal("0.001")


def test_실비가_없으면_해당_없음이다() -> None:
    assert read_actual_cost(_SSE) is None


def test_답에_DONE_이_들어도_사건을_안_버린다() -> None:
    body = (
        b"event: response.completed\n"
        b'data: {"response":{"output_text":"[DONE]","usage":{"input_tokens":5}}}\n\n'
        b"data: [DONE]\n\n"
    )
    usage = read_usage(body)
    assert usage is not None and usage.input_tokens == 5
