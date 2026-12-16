"""모델 게이트웨이 연결입니다. 모델 호출 풀과 웹 검색 풀을 열고, 기동 때 설정이 게이트웨이와 맞는지 확인합니다."""

from contextlib import AsyncExitStack

import httpx

from heymoa.infrastructure.config.settings import LlmSettings
from heymoa.infrastructure.connections import Connection
from heymoa.infrastructure.llm.gateway.cost_tap import CostLedger, build_gateway_http_client
from heymoa.infrastructure.llm.gateway.startup import HttpGatewayEndpoints, verify_gateway
from heymoa.infrastructure.policies.loading import Policies

__all__ = ["GatewayConnection", "build_gateway_client"]


class GatewayConnection(Connection):
    """모델 게이트웨이 연결입니다. `model_http` 는 실비를 `cost_ledger` 에 적고, `web_http` 는 웹 검색과 제목 짓기가 씁니다.

    `web_http` 는 게이트웨이 인증을 실으므로 게이트웨이 밖으로 보내지 않습니다.
    """

    model_http: httpx.AsyncClient
    web_http: httpx.AsyncClient

    def __init__(self, settings: LlmSettings, policies: Policies) -> None:
        self._settings = settings
        self._policies = policies
        self.cost_ledger = CostLedger()

    async def open(self, stack: AsyncExitStack) -> None:
        self.web_http = await stack.enter_async_context(
            httpx.AsyncClient(
                base_url=self._settings.base_url,
                headers={"Authorization": f"Bearer {self._settings.api_key.get_secret_value()}"},
            )
        )
        self.model_http = await stack.enter_async_context(
            build_gateway_http_client(
                self._settings.base_url,
                self._policies.gateway.request_timeout_seconds,
                self.cost_ledger,
            )
        )

    async def check(self) -> None:
        """정책의 모델 호출 자리가 게이트웨이 모델 목록과 맞는지 확인합니다."""
        policies = self._policies
        async with build_gateway_client(self._settings, policies) as client:
            await verify_gateway(
                policies.call_sites(), policies.gateway, HttpGatewayEndpoints(client)
            )


def build_gateway_client(settings: LlmSettings, policies: Policies) -> httpx.AsyncClient:
    """기동 검증용 게이트웨이 클라이언트를 만듭니다.

    Raises:
        ValueError: 게이트웨이 주소가 비어 있습니다.
    """
    if not settings.base_url:
        raise ValueError("GATEWAY_BASE_URL이 비었습니다. 게이트웨이 주소가 있어야 기동합니다")
    return httpx.AsyncClient(
        base_url=settings.base_url,
        timeout=policies.gateway.request_timeout_seconds,
        headers={"Authorization": f"Bearer {settings.api_key.get_secret_value()}"},
    )
