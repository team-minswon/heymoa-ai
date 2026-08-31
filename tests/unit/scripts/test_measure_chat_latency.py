"""계측이 갈아 끼우는 정책도 검증을 지나는가.

**축을 바꾸는 자리가 곧 검증을 건너뛰기 쉬운 자리입니다.** 여기서 맨이름이 통과하면
그 회차는 게이트웨이 404 만 재고 끝납니다.
"""

import pytest
from pydantic import ValidationError
from scripts.measure_chat_latency import Cell, _tweaked

from tests.factories.policies import chat_policy


def test_맨이름을_주면_거절한다() -> None:
    with pytest.raises(ValidationError, match="slug"):
        _tweaked(chat_policy(), Cell("model", "gpt-5", model="gpt-5"))


def test_slug를_주면_그_이름으로_바꾼다() -> None:
    tweaked = _tweaked(chat_policy(), Cell("model", "mini", model="openai/gpt-5-mini"))

    assert tweaked.profiles["chat"].orchestrator.model == "openai/gpt-5-mini"
