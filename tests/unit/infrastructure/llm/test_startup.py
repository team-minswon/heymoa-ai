"""기동 검증이 표준을 어긴 설정을 각각 다른 이유로 막는가."""

import pytest

from heymoa.application.policies.gateway import EmbeddingSpec, GatewayPolicy
from heymoa.application.policies.nodes import Capability, NodeSpec
from heymoa.infrastructure.llm.startup import (
    GatewayEndpoint,
    GatewayStandardError,
    verify_gateway,
)


class _Catalog:
    """slug 마다 게이트웨이가 신고하는 provider 목록입니다."""

    def __init__(self, endpoints: dict[str, tuple[GatewayEndpoint, ...]]) -> None:
        self._endpoints = endpoints

    async def endpoints_of(self, slug: str) -> tuple[GatewayEndpoint, ...]:
        return self._endpoints.get(slug, ())


class _Spec(NodeSpec):
    def required_capabilities(self) -> frozenset[Capability]:
        return super().required_capabilities() | {Capability.STRUCTURED_OUTPUTS}


def _policy(*allowed: str) -> GatewayPolicy:
    return GatewayPolicy(
        request_timeout_seconds=120,
        allowed_providers=allowed,
        embedding=EmbeddingSpec(
            model="openai/text-embedding-3-small", timeout_seconds=20, max_chunk_size=500
        ),
    )


def _spec() -> _Spec:
    return _Spec(model="openai/gpt-5.6-luna", effort="low", prompt="live/context")


def _full() -> GatewayEndpoint:
    return GatewayEndpoint(
        provider="OpenAI",
        parameters=frozenset({"structured_outputs", "tools", "reasoning_effort"}),
    )


async def test_허용_목록이_비면_기동을_막는다() -> None:
    catalog = _Catalog({"openai/gpt-5.6-luna": (_full(),)})

    with pytest.raises(GatewayStandardError, match="허용 provider"):
        await verify_gateway([_spec()], _policy(), catalog)


async def test_없는_slug_는_기동을_막는다() -> None:
    with pytest.raises(GatewayStandardError, match="없는 모델"):
        await verify_gateway([_spec()], _policy("openai"), _Catalog({}))


async def test_허용된_provider_가_그_모델을_안_주면_기동을_막는다() -> None:
    catalog = _Catalog({"openai/gpt-5.6-luna": (_full(),)})

    with pytest.raises(GatewayStandardError, match="제공하지 않습니다"):
        await verify_gateway([_spec()], _policy("groq"), catalog)


async def test_요구한_기능을_안_신고하면_기동을_막는다() -> None:
    thin = GatewayEndpoint(provider="OpenAI", parameters=frozenset({"tools"}))
    catalog = _Catalog({"openai/gpt-5.6-luna": (thin,)})

    with pytest.raises(GatewayStandardError, match="structured_outputs"):
        await verify_gateway([_spec()], _policy("openai"), catalog)


async def test_허용된_provider_하나만_기능을_갖춰도_통과한다() -> None:
    thin = GatewayEndpoint(provider="Azure", parameters=frozenset({"tools"}))
    catalog = _Catalog({"openai/gpt-5.6-luna": (thin, _full())})

    await verify_gateway([_spec()], _policy("openai", "azure"), catalog)


async def test_provider_이름은_대소문자를_무시하고_통째로_맞춘다() -> None:
    bedrock = GatewayEndpoint(
        provider="Amazon Bedrock",
        parameters=frozenset({"structured_outputs", "reasoning_effort"}),
    )
    catalog = _Catalog({"openai/gpt-5.6-luna": (bedrock,)})

    await verify_gateway([_spec()], _policy("amazon bedrock"), catalog)
