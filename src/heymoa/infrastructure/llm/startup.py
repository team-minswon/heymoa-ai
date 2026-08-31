"""기동에서 설정이 게이트웨이와 맞는지 봅니다. **표준이 문서가 아니라 검사입니다.**

어긋난 것을 여기서 못 막으면 첫 회의에서 드러나고, 그때는 이미 사용자가 기다리고 있습니다.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from heymoa.application.policies.gateway import GatewayPolicy
from heymoa.application.policies.nodes import ModelSpec
from heymoa.infrastructure.llm.models import provider_slug, provider_slugs

__all__ = [
    "GatewayEndpoint",
    "GatewayEndpoints",
    "GatewayStandardError",
    "HttpGatewayEndpoints",
    "verify_embeddings",
    "verify_gateway",
]

PROBE_TEXT = "기동 확인"


class GatewayStandardError(RuntimeError):
    """기동을 막는 설정 불일치입니다."""


@dataclass(frozen=True, slots=True)
class GatewayEndpoint:
    """slug 하나를 실제로 제공하는 provider 하나입니다."""

    provider: str
    parameters: frozenset[str]


class GatewayEndpoints(Protocol):
    async def endpoints_of(self, slug: str) -> tuple[GatewayEndpoint, ...]:
        """그 slug 를 제공하는 provider 전부입니다. 모르는 slug 면 빈 튜플입니다."""
        ...


async def verify_gateway(
    specs: Iterable[ModelSpec], policy: GatewayPolicy, endpoints: GatewayEndpoints
) -> None:
    """정책이 부르는 모든 자리가 허용된 provider 에서 실제로 도는지 봅니다.

    어긋난 이유마다 다른 예외 문구를 냅니다 — 하나가 나머지를 가리면 고치는 사람이
    같은 기동을 여러 번 돌게 됩니다.
    """
    allowed = provider_slugs(policy.allowed_providers)
    if not allowed:
        raise GatewayStandardError(
            "게이트웨이 허용 provider 목록이 비었습니다. 빈 목록은 제한 없음이 아니라 통제 포기입니다"
        )
    served = _Served(endpoints)
    for spec in specs:
        await _verify_spec(spec, allowed, served)


async def _verify_spec(spec: ModelSpec, allowed: frozenset[str], catalog: "_Served") -> None:
    """**자리마다 따로 봅니다.** 라우팅이 요청마다 갈리므로 요구를 합치면 멀쩡한 조합이
    기동을 막습니다 — 자리 A 는 도구를 쓰는 엔드포인트로, 자리 B 는 구조화 출력을 쓰는
    엔드포인트로 가면 됩니다."""
    served = await catalog.of(spec.model)
    if not served:
        raise GatewayStandardError(f"게이트웨이에 없는 모델입니다: {spec.model}")
    permitted = _permitted(spec, allowed)
    usable = tuple(each for each in served if provider_slug(each.provider) in permitted)
    if not usable:
        raise GatewayStandardError(
            f"허용된 provider 가 이 모델을 제공하지 않습니다: model={spec.model} "
            f"allowed={sorted(permitted)} available={sorted({each.provider for each in served})}"
        )
    _reject_missing_capabilities(spec, usable)


def _permitted(spec: ModelSpec, allowed: frozenset[str]) -> frozenset[str]:
    """이 자리가 실제로 나갈 수 있는 provider 입니다.

    **자리별 목록은 전역을 좁히기만 합니다.** 전역 밖을 가리키면 통제선을 넘는
    설정이라 기동을 막습니다 — 그대로 두면 매 호출이 404 이거나 목록 밖으로 나갑니다.
    """
    if not spec.providers:
        return allowed
    narrowed = provider_slugs(spec.providers)
    outside = narrowed - allowed
    if outside:
        raise GatewayStandardError(
            f"자리별 provider 가 전역 허용 목록 밖입니다: model={spec.model} "
            f"outside={sorted(outside)} allowed={sorted(allowed)}"
        )
    return narrowed


def _reject_missing_capabilities(spec: ModelSpec, usable: tuple[GatewayEndpoint, ...]) -> None:
    """허용된 provider 중 **하나라도** 다 갖추면 통과입니다.

    **실제 라우팅이 그 엔드포인트로 간다는 보장은 없습니다.** 게이트웨이에 그렇게 시키는
    인자(`require_parameters`)를 안 싣기 때문입니다 — 우리가 보내는 인자와 provider 가
    신고하는 어휘가 같은 집합이 아니라, 켜면 매칭이 0 이 되어 모든 호출이 404 입니다.

    그래서 여기서 막는 것은 "요구를 갖춘 엔드포인트가 **하나도 없는** 설정"이고, 갖춘
    엔드포인트가 있는데 다른 쪽으로 라우팅되는 것은 못 막습니다. 그 실패는 호출 시점에
    납니다.
    """
    required = {capability.value for capability in spec.required_capabilities()}
    if any(required <= each.parameters for each in usable):
        return
    missing = sorted(required - set().union(*(each.parameters for each in usable)))
    raise GatewayStandardError(
        f"요구한 기능을 신고하는 provider 가 없습니다: model={spec.model} missing={missing}"
    )


class _Served:
    """slug 하나를 한 번만 조회합니다. 자리 수만큼 왕복하면 기동이 그만큼 느려집니다."""

    def __init__(self, endpoints: GatewayEndpoints) -> None:
        self._endpoints = endpoints
        self._cache: dict[str, tuple[GatewayEndpoint, ...]] = {}

    async def of(self, slug: str) -> tuple[GatewayEndpoint, ...]:
        if slug not in self._cache:
            self._cache[slug] = await self._endpoints.endpoints_of(slug)
        return self._cache[slug]


class EmbeddingProbe(Protocol):
    async def aembed_query(self, text: str) -> list[float]:
        """한 문장을 벡터로 만듭니다."""
        ...


async def verify_embeddings(probe: EmbeddingProbe) -> None:
    """임베딩은 살아있음만 봅니다. **이 비대칭을 숨기지 않습니다.**

    게이트웨이 모델 목록에 임베딩 모델이 하나도 없어서 능력을 대조할 대상이 없습니다.
    호출 자체는 되므로 한 번 불러 보고, 안 되면 기동을 막습니다.
    """
    if not await probe.aembed_query(PROBE_TEXT):
        raise GatewayStandardError("임베딩이 빈 벡터를 돌려줬습니다")


class HttpGatewayEndpoints:
    """게이트웨이의 모델 목록을 읽습니다. 기동에서만 씁니다."""

    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def endpoints_of(self, slug: str) -> tuple[GatewayEndpoint, ...]:
        response = await self._client.get(f"/models/{slug}/endpoints")
        if response.status_code == httpx.codes.NOT_FOUND:
            return ()
        response.raise_for_status()
        data = response.json().get("data", {})
        return tuple(_endpoint(each) for each in data.get("endpoints", []))


def _endpoint(raw: Any) -> GatewayEndpoint:
    return GatewayEndpoint(
        provider=str(raw.get("provider_name", "")),
        parameters=frozenset(str(name) for name in raw.get("supported_parameters", [])),
    )
