"""기동 검증이 표준을 어긴 설정을 각각 다른 이유로 막는가."""

from collections.abc import Callable

import httpx
import pytest

from heymoa.application.policies.gateway import EmbeddingSpec, GatewayPolicy
from heymoa.application.policies.nodes import Capability, NodeSpec
from heymoa.infrastructure.llm.startup import (
    PROBE_TEXT,
    GatewayEndpoint,
    GatewayStandardError,
    HttpGatewayEndpoints,
    verify_embeddings,
    verify_gateway,
)


class _Catalog:
    """slug 마다 게이트웨이가 신고하는 provider 목록입니다."""

    def __init__(self, endpoints: dict[str, tuple[GatewayEndpoint, ...]]) -> None:
        self._endpoints = endpoints
        self.asked: list[str] = []

    async def endpoints_of(self, slug: str) -> tuple[GatewayEndpoint, ...]:
        self.asked.append(slug)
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
        parameters=frozenset({"structured_outputs", "tools", "reasoning"}),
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


async def test_허용_목록에_슬러그를_적어도_신고_이름과_맞는다() -> None:
    """**요청이 싣는 어휘가 슬러그입니다.** 기동 검증만 이름 형태를 요구하면, 슬러그를
    적은 설정이 요청은 멀쩡한데 기동에서만 막힙니다."""
    bedrock = GatewayEndpoint(
        provider="Amazon Bedrock",
        parameters=frozenset({"structured_outputs", "reasoning"}),
    )
    catalog = _Catalog({"openai/gpt-5.6-luna": (bedrock,)})

    await verify_gateway([_spec()], _policy("amazon-bedrock"), catalog)


async def test_provider_이름은_대소문자를_무시하고_통째로_맞춘다() -> None:
    bedrock = GatewayEndpoint(
        provider="Amazon Bedrock",
        parameters=frozenset({"structured_outputs", "reasoning"}),
    )
    catalog = _Catalog({"openai/gpt-5.6-luna": (bedrock,)})

    await verify_gateway([_spec()], _policy("amazon bedrock"), catalog)


class _ToolSpec(NodeSpec):
    def required_capabilities(self) -> frozenset[Capability]:
        return super().required_capabilities() | {Capability.TOOLS}


async def test_한_자리의_요구가_다른_자리에_가려지지_않는다() -> None:
    """slug 로만 묶고 요구를 덮어쓰면, 늦게 온 자리가 앞 자리의 요구를 지웁니다."""
    without_tools = GatewayEndpoint(
        provider="OpenAI", parameters=frozenset({"structured_outputs", "reasoning"})
    )
    catalog = _Catalog({"openai/gpt-5.6-luna": (without_tools,)})
    tools = _ToolSpec(model="openai/gpt-5.6-luna", effort="low", prompt="chat/note")

    with pytest.raises(GatewayStandardError, match="tools"):
        await verify_gateway([tools, _spec()], _policy("openai"), catalog)


class _Probe:
    def __init__(self, vector: list[float]) -> None:
        self.vector = vector
        self.texts: list[str] = []

    async def aembed_query(self, text: str) -> list[float]:
        self.texts.append(text)
        return self.vector


async def test_임베딩이_빈_벡터를_주면_기동을_막는다() -> None:
    """빈 벡터를 성공으로 세면 색인이 조용히 비고, 회의 중에야 드러납니다."""
    with pytest.raises(GatewayStandardError, match="빈 벡터"):
        await verify_embeddings(_Probe([]))


async def test_임베딩은_실제로_한_번_불러_본다() -> None:
    """모델 목록에 임베딩이 없어서 대조할 능력이 없습니다. 살아있음만 봅니다."""
    probe = _Probe([0.1, 0.2])

    await verify_embeddings(probe)

    assert probe.texts == [PROBE_TEXT]


def _endpoints(handler: Callable[[httpx.Request], httpx.Response]) -> HttpGatewayEndpoints:
    transport = httpx.MockTransport(handler)
    return HttpGatewayEndpoints(
        httpx.AsyncClient(transport=transport, base_url="https://gw.example/api/v1")
    )


async def test_게이트웨이가_모르는_slug_는_빈_목록이다() -> None:
    """404 를 오류로 올리면 "없는 모델" 이라는 이유가 HTTP 오류에 가려집니다."""
    endpoints = _endpoints(lambda request: httpx.Response(404, json={"error": "not found"}))

    assert await endpoints.endpoints_of("openai/없는모델") == ()


async def test_게이트웨이가_신고한_provider_와_파라미터를_읽는다() -> None:
    body = {
        "data": {
            "endpoints": [
                {
                    "provider_name": "Azure",
                    "supported_parameters": ["structured_outputs", "tools"],
                }
            ]
        }
    }
    endpoints = _endpoints(lambda request: httpx.Response(200, json=body))

    assert await endpoints.endpoints_of("openai/gpt-5.6-luna") == (
        GatewayEndpoint(provider="Azure", parameters=frozenset({"structured_outputs", "tools"})),
    )


async def test_게이트웨이가_5xx_면_기동이_통과하지_않는다() -> None:
    """빈 목록으로 삼키면 게이트웨이가 아픈 날 검증이 통째로 무의미해집니다."""
    endpoints = _endpoints(lambda request: httpx.Response(503, text="upstream down"))

    with pytest.raises(httpx.HTTPStatusError):
        await endpoints.endpoints_of("openai/gpt-5.6-luna")


async def test_자리마다_다른_엔드포인트로_가도_된다() -> None:
    """**요구는 자리마다 갈립니다.** 합쳐서 한 엔드포인트에 다 요구하면, 자리마다 다른
    엔드포인트로 가면 되는 멀쩡한 조합이 기동을 막습니다."""
    tools_only = GatewayEndpoint(provider="OpenAI", parameters=frozenset({"tools", "reasoning"}))
    schema_only = GatewayEndpoint(
        provider="Azure", parameters=frozenset({"structured_outputs", "reasoning"})
    )
    catalog = _Catalog({"openai/gpt-5.6-luna": (tools_only, schema_only)})
    tools = _ToolSpec(model="openai/gpt-5.6-luna", effort="low", prompt="chat/note")

    await verify_gateway([tools, _spec()], _policy("openai", "azure"), catalog)


async def test_같은_slug_는_한_번만_조회한다() -> None:
    """자리마다 판정하되 조회는 아낍니다. 자리 수만큼 왕복하면 기동이 그만큼 느려집니다."""
    catalog = _Catalog({"openai/gpt-5.6-luna": (_full(),)})
    tools = _ToolSpec(model="openai/gpt-5.6-luna", effort="low", prompt="chat/note")

    await verify_gateway([tools, _spec(), tools], _policy("openai"), catalog)

    assert catalog.asked == ["openai/gpt-5.6-luna"]


class _NarrowedSpec(_Spec):
    """자리별로 좁힌 자리입니다."""


async def test_자리별_목록으로_좁혀_기능을_본다() -> None:
    """**전역으로 보면 다른 provider 가 갖춘 기능이 이 자리를 통과시킵니다.**
    자리가 좁혀 놓은 곳으로만 라우팅되므로 그 안에서 봐야 합니다."""
    thin = GatewayEndpoint(provider="Azure", parameters=frozenset({"reasoning"}))
    catalog = _Catalog({"openai/gpt-5.6-luna": (thin, _full())})
    narrowed = _NarrowedSpec(
        model="openai/gpt-5.6-luna", effort="low", prompt="live/context", providers=("azure",)
    )

    with pytest.raises(GatewayStandardError, match="structured_outputs"):
        await verify_gateway([narrowed], _policy("openai", "azure"), catalog)


async def test_전역_목록_밖으로_좁히면_기동을_막는다() -> None:
    """전역이 통제선입니다. 자리가 그 밖을 가리키면 매 호출이 404 이거나 통제를 벗어납니다."""
    catalog = _Catalog({"openai/gpt-5.6-luna": (_full(),)})
    narrowed = _NarrowedSpec(
        model="openai/gpt-5.6-luna", effort="low", prompt="live/context", providers=("groq",)
    )

    with pytest.raises(GatewayStandardError, match="전역"):
        await verify_gateway([narrowed], _policy("openai"), catalog)


async def test_자리별_목록의_일부만_전역_밖이어도_기동을_막는다() -> None:
    """**밖의 것만 조용히 빼면 통제선을 넘은 설정이 통과합니다.** 운영자는 자기가 적은
    목록으로 도는 줄 알고, 실제로는 하나가 사라진 목록으로 돕니다."""
    catalog = _Catalog({"openai/gpt-5.6-luna": (_full(),)})
    narrowed = _NarrowedSpec(
        model="openai/gpt-5.6-luna",
        effort="low",
        prompt="live/context",
        providers=("openai", "groq"),
    )

    with pytest.raises(GatewayStandardError, match="groq"):
        await verify_gateway([narrowed], _policy("openai", "azure"), catalog)


async def test_자리별_목록도_어휘를_정규화해_전역과_맞춘다() -> None:
    """전역은 슬러그로, 자리는 신고 이름으로 적을 수 있습니다. 한쪽만 정규화하면
    멀쩡한 설정이 "전역 밖" 으로 기동을 막습니다."""
    catalog = _Catalog({"openai/gpt-5.6-luna": (_full(),)})
    narrowed = _NarrowedSpec(
        model="openai/gpt-5.6-luna",
        effort="low",
        prompt="live/context",
        providers=(" OpenAI ",),
    )

    await verify_gateway([narrowed], _policy("openai"), catalog)


async def test_자리별_목록에_같은_이름이_겹쳐도_통과한다() -> None:
    """겹친 것을 밖으로 세면 사람이 두 번 적었다는 이유로 기동이 막힙니다."""
    catalog = _Catalog({"openai/gpt-5.6-luna": (_full(),)})
    narrowed = _NarrowedSpec(
        model="openai/gpt-5.6-luna",
        effort="low",
        prompt="live/context",
        providers=("openai", "OpenAI"),
    )

    await verify_gateway([narrowed], _policy("openai"), catalog)


async def test_자리별_목록에_빈_이름이_섞이면_기동을_막는다() -> None:
    """빈 칸은 전역 어디도 안 가리킵니다. 통과시키면 매 호출이 404 입니다."""
    catalog = _Catalog({"openai/gpt-5.6-luna": (_full(),)})
    narrowed = _NarrowedSpec(
        model="openai/gpt-5.6-luna", effort="low", prompt="live/context", providers=("openai", "")
    )

    with pytest.raises(GatewayStandardError, match="전역"):
        await verify_gateway([narrowed], _policy("openai"), catalog)


def _policy_with_embedding(*allowed: str, embedding_providers: tuple[str, ...]) -> GatewayPolicy:
    return GatewayPolicy(
        request_timeout_seconds=120,
        allowed_providers=allowed,
        embedding=EmbeddingSpec(
            model="openai/text-embedding-3-small",
            timeout_seconds=20,
            providers=embedding_providers,
        ),
    )


@pytest.mark.xfail(
    reason="임베딩 자리의 provider 목록을 전역과 대조하는 자리가 없습니다. "
    "`call_sites()` 가 임베딩을 빼고, 조립은 `spec.providers or 전역` 으로 그대로 씁니다",
    strict=True,
)
async def test_임베딩_자리가_전역_밖으로_좁혀도_기동을_막는다() -> None:
    """**전사 원문이 이 요청으로 나갑니다.**

    자리별 목록은 전역을 좁히기만 한다는 것이 통제선인데, 그 통제가 정작 원문을
    들고 나가는 자리에서만 안 걸립니다.
    """
    policy = _policy_with_embedding("openai", "azure", embedding_providers=("groq",))

    with pytest.raises(GatewayStandardError, match="전역"):
        await verify_gateway([], policy, _Catalog({}))
