"""기동 때 설정이 게이트웨이와 맞는지 확인합니다."""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from heymoa.application.policies.gateway import GatewayPolicy
from heymoa.application.policies.nodes import ModelSpec
from heymoa.infrastructure.llm.gateway.client_factory import provider_slug, provider_slugs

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
        """그 slug 를 제공하는 provider 를 모두 돌려줍니다.

        Returns:
            모르는 slug 면 빈 튜플입니다.
        """
        ...


async def verify_gateway(
    specs: Iterable[ModelSpec], policy: GatewayPolicy, endpoints: GatewayEndpoints
) -> None:
    """정책이 부르는 모든 자리가 허용된 provider 에서 실제로 도는지 확인합니다. 어긋난 이유마다 다른 예외 문구를 냅니다."""
    allowed = provider_slugs(policy.allowed_providers)
    if not allowed:
        raise GatewayStandardError(
            "게이트웨이 허용 provider 목록이 비었습니다. 빈 목록은 제한 없음이 아니라 통제 포기입니다"
        )
    call_sites = tuple(specs)
    for site in (*call_sites, policy.embedding):
        _reject_outside_global(site, allowed)
    served = _Served(endpoints)
    for spec in call_sites:
        await _verify_spec(spec, _permitted(spec, allowed), served)


async def _verify_spec(spec: ModelSpec, permitted: frozenset[str], catalog: "_Served") -> None:
    """자리 하나의 설정을 확인합니다."""
    served = await catalog.of(spec.model)
    if not served:
        raise GatewayStandardError(f"게이트웨이에 없는 모델입니다: {spec.model}")
    usable = tuple(each for each in served if provider_slug(each.provider) in permitted)
    if not usable:
        raise GatewayStandardError(
            f"허용된 provider 가 이 모델을 제공하지 않습니다: model={spec.model} "
            f"allowed={sorted(permitted)} available={sorted({each.provider for each in served})}"
        )
    _reject_missing_capabilities(spec, usable)


def _reject_outside_global(spec: ModelSpec, allowed: frozenset[str]) -> None:
    """자리별 provider 목록이 전역 목록 밖을 가리키면 기동을 막습니다."""
    outside = provider_slugs(spec.providers) - allowed
    if outside:
        raise GatewayStandardError(
            f"자리별 provider 가 전역 허용 목록 밖입니다: model={spec.model} "
            f"outside={sorted(outside)} allowed={sorted(allowed)}"
        )


def _permitted(spec: ModelSpec, allowed: frozenset[str]) -> frozenset[str]:
    """이 자리가 실제로 나갈 수 있는 provider 를 돌려줍니다.

    Returns:
        자리에 목록이 없으면 전역 목록입니다.
    """
    return provider_slugs(spec.providers) if spec.providers else allowed


def _reject_missing_capabilities(spec: ModelSpec, usable: tuple[GatewayEndpoint, ...]) -> None:
    """허용된 provider 중 요구한 기능을 모두 갖춘 엔드포인트가 하나도 없으면 기동을 막습니다."""
    required = {capability.value for capability in spec.required_capabilities()}
    if any(required <= each.parameters for each in usable):
        return
    missing = sorted(required - set().union(*(each.parameters for each in usable)))
    raise GatewayStandardError(
        f"요구한 기능을 신고하는 provider 가 없습니다: model={spec.model} missing={missing}"
    )


class _Served:
    """slug 하나를 한 번만 조회합니다."""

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
    """임베딩 모델을 한 번 불러 보고, 안 되면 기동을 막습니다."""
    if not await probe.aembed_query(PROBE_TEXT):
        raise GatewayStandardError("임베딩이 빈 벡터를 돌려줬습니다")


class HttpGatewayEndpoints:
    """게이트웨이의 모델 목록을 읽습니다. 기동 때만 씁니다."""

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
