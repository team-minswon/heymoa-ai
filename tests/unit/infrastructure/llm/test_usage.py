"""두 표면의 사용량이 같은 모양으로 정규화되는가.

게이트웨이는 표면마다 키 이름이 다릅니다. 집계는 정규화된 값만 읽습니다.
"""

from heymoa.infrastructure.llm.gateway.usage import normalize


def test_responses_표면을_읽는다() -> None:
    usage = {
        "input_tokens": 100,
        "input_tokens_details": {"cached_tokens": 40},
        "output_tokens": 30,
        "output_tokens_details": {"reasoning_tokens": 20},
    }

    assert normalize(usage).cache_read_tokens == 40


def test_chat_completions_표면을_읽는다() -> None:
    usage = {
        "prompt_tokens": 100,
        "prompt_tokens_details": {"cached_tokens": 40, "cache_write_tokens": 10},
        "completion_tokens": 30,
        "completion_tokens_details": {"reasoning_tokens": 20},
    }

    assert normalize(usage).cache_write_tokens == 10


def test_두_표면이_같은_모양으로_나온다() -> None:
    responses = normalize(
        {
            "input_tokens": 100,
            "input_tokens_details": {"cached_tokens": 40},
            "output_tokens": 30,
            "output_tokens_details": {"reasoning_tokens": 20},
        }
    )
    completions = normalize(
        {
            "prompt_tokens": 100,
            "prompt_tokens_details": {"cached_tokens": 40},
            "completion_tokens": 30,
            "completion_tokens_details": {"reasoning_tokens": 20},
        }
    )

    assert responses == completions


def test_langchain_이_정규화한_모양도_읽는다() -> None:
    """콜백이 주는 `usage_metadata` 입니다. 키가 또 다릅니다."""
    usage = {
        "input_tokens": 100,
        "input_token_details": {"cache_read": 40, "cache_creation": 10},
        "output_tokens": 30,
        "output_token_details": {"reasoning": 20},
    }

    assert (normalize(usage).cache_read_tokens, normalize(usage).reasoning_tokens) == (40, 20)


def test_없는_사용량은_0으로_센다() -> None:
    assert normalize(None).input_tokens == 0


def test_모르는_값은_0으로_센다() -> None:
    """계측이 응답을 받은 뒤에 붙어서, 여기서 터지면 그 응답을 버립니다."""
    assert normalize({"input_tokens": "많이"}).input_tokens == 0


def test_두_이름이_같이_오면_앞의_것을_쓴다() -> None:
    """게이트웨이가 두 표면의 키를 함께 실어 보낼 때, 무엇이 이기는지가 정해져 있어야 합니다."""
    assert normalize({"input_tokens": 7, "prompt_tokens": 999}).input_tokens == 7


def test_상세도_앞의_이름을_먼저_찾는다() -> None:
    usage = {
        "input_tokens_details": {"cached_tokens": 7},
        "prompt_tokens_details": {"cached_tokens": 999},
    }

    assert normalize(usage).cache_read_tokens == 7


def test_상세가_없으면_캐시를_0으로_센다() -> None:
    """**꼬리를 뒤지지 않습니다.** 상세 밖에서 비슷한 이름을 주우면 다른 값이 캐시로 들어옵니다."""
    assert normalize({"input_tokens": 100, "cached_tokens": 40}).cache_read_tokens == 0


def test_상세가_매핑이_아니면_0으로_센다() -> None:
    assert normalize({"input_tokens_details": None}).cache_read_tokens == 0


def test_라이브러리_변환기를_지난_캐시_토큰을_읽는다() -> None:
    """게이트웨이가 준 raw usage 가 우리 파서에 닿을 때까지 이름이 유지되는가.

    우리가 만든 dict 만 넣으면 라이브러리가 이름을 바꿔도 안 빨개집니다. 그래서 실제
    변환기를 지나게 합니다 — 그 자리가 공개면이 아니라 private 함수뿐입니다.
    """
    from langchain_openai.chat_models.base import _create_usage_metadata_responses

    converted = _create_usage_metadata_responses(
        {
            "input_tokens": 1000,
            "input_tokens_details": {"cached_tokens": 400, "cache_write_tokens": 100},
            "output_tokens": 30,
            "output_tokens_details": {"reasoning_tokens": 20},
        }
    )
    counted = normalize(dict(converted))

    assert (counted.cache_read_tokens, counted.cache_write_tokens) == (400, 100)


def test_사용량이_없으면_결손이다() -> None:
    """0 과 "못 읽음" 이 같은 모양이면 로그만 봐서 갈리지 않습니다."""
    assert normalize(None).unreadable


def test_아는_이름으로_다_읽으면_결손이_아니다() -> None:
    usage = {
        "input_tokens": 1000,
        "input_token_details": {"cache_read": 400},
        "output_tokens": 30,
    }

    assert not normalize(usage).unreadable


def test_상세가_아예_없으면_결손이_아니다() -> None:
    """캐시를 안 쓴 호출입니다. 자리가 비어 있는 것과 못 읽은 것은 다릅니다."""
    assert not normalize({"input_tokens": 1000}).unreadable


def test_상세에_아는_이름이_하나도_없으면_결손이다() -> None:
    """`service_tier` 접두사가 붙는 자리입니다. 토큰은 멀쩡히 읽히고 캐시만 0 이 됩니다."""
    usage = {"input_tokens": 1000, "input_token_details": {"flex_cache_read": 400}}

    assert normalize(usage).unreadable


def test_최상위에_아는_이름이_하나도_없으면_결손이다() -> None:
    assert normalize({"tokens_used": 1000}).unreadable


def test_빈_사용량도_결손이다() -> None:
    """`None` 과 `{}` 는 같은 뜻입니다 — 게이트웨이가 사용량을 아예 안 준 호출입니다."""
    assert normalize({}).unreadable


def test_상세_자리에_매핑이_아닌_값이_오면_결손이다() -> None:
    """자리가 비어 있는 것이 아니라 우리가 못 읽는 모양이 놓인 것입니다."""
    usage = {"input_tokens": 1000, "input_tokens_details": "이상함"}

    assert normalize(usage).unreadable
