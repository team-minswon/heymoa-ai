"""Responses API 분기로 실제 모델을 한 번 부릅니다. **과금됩니다.**

이 전환이 깨지는 방식은 전부 조용합니다. `to_visible_text`는 모르는 블록을 버리고,
스트림 계층은 빈 텍스트면 그냥 돌아가고, 계측은 없는 값을 0으로 셉니다. 그래서
대본 모델로는 구조적으로 못 잡습니다 — 대본은 청크를 직접 내서 어떤 인자를 켜든
초록입니다. 이 레포가 같은 자리에서 두 번 물렸습니다.

여기서 보는 것은 답의 품질이 아니라 **토큰이 흐르는가**와 **사용량이 실리는가**입니다.
"""

from typing import Any

import pytest
from langchain_core.messages import HumanMessage

from heymoa.application.policies.nodes import NodeSpec
from heymoa.infrastructure.agent.chatbot.visible_text import to_visible_text
from heymoa.infrastructure.llm.gateway.client_factory import ClientOptions, build
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.runtime import Settings
from tests.evaluation.execution import require_api_key

PROMPT = "한 문장으로 자기소개를 해 주세요."


@pytest.fixture(scope="module")
def spec() -> NodeSpec:
    """운영에서 실제로 쓰는 자리를 그대로 씁니다. yml이 모델을 바꾸면 이 테스트도 따라갑니다."""
    return load_policies().chat.profiles["workspace"].orchestrator


@pytest.fixture(scope="module")
async def chunks(spec: NodeSpec) -> list[Any]:
    """실물 호출은 여기 한 번뿐입니다. 아래 테스트들이 결과를 나눠 봅니다."""
    settings = Settings.from_env()
    key = settings.llm.api_key.get_secret_value()
    require_api_key(key)
    gateway = load_policies().gateway
    model = build(
        ClientOptions.of(spec, gateway.allowed_providers),
        key,
        settings.llm.base_url,
        timeout_seconds=gateway.request_timeout_seconds,
    )
    return [chunk async for chunk in model.astream([HumanMessage(PROMPT)])]


async def test_추론_강도가_거부되지_않는다(chunks: list[Any]) -> None:
    """**yml에 적힌 강도로 실제 호출이 끝까지 갔는지만 봅니다.**

    지원 안 하는 값이면 위 fixture의 호출이 400으로 끝나서 여기 오지도 못합니다.
    받아들이는 척하고 조용히 무시하는 경우는 이 층에서 못 가릅니다 — 그건 응답
    토큰 수를 전후로 비교해야 보입니다.
    """
    assert chunks


async def test_토큰이_두_번_넘게_흐른다(chunks: list[Any]) -> None:
    """**안 흐르면 채팅 답이 사용자에게 한 글자도 안 갑니다.**

    한 번만 오면 스트리밍이 아니라 완성본을 통째로 받은 것입니다.
    """
    assert len([c for c in chunks if to_visible_text(c.content)]) >= 2


async def test_프리필_상세가_실린다(chunks: list[Any]) -> None:
    """**이 키가 없으면 이 전환의 성패를 아무도 못 봅니다.**

    `cache_hit_ratio`와 `cache_write_ratio`가 통째로 0으로 찍히는데, 캐시가 안 걸린
    것과 지표가 사라진 것이 로그에서 안 갈립니다.
    """
    usage = next(c.usage_metadata for c in chunks if getattr(c, "usage_metadata", None))

    assert "cache_read" in usage["input_token_details"]
