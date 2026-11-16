"""모델 게이트웨이입니다. 모델 호출 풀과 웹 검색 풀을 열고, 기동 때 설정이 게이트웨이와 맞는지 봅니다."""

from contextlib import AsyncExitStack

import httpx

from heymoa.infrastructure.config.settings import LlmSettings
from heymoa.infrastructure.connections import Connection
from heymoa.infrastructure.llm.cost_tap import CostLedger, build_gateway_http_client
from heymoa.infrastructure.llm.startup import HttpGatewayEndpoints, verify_gateway
from heymoa.infrastructure.policies.loading import Policies

__all__ = ["GatewayConnection", "build_gateway_client"]


class GatewayConnection(Connection):
    """`model_http` 는 실비를 `cost_ledger` 에 적고, `web_http` 는 웹 검색과 제목 짓기가 씁니다.

    `web_http` 는 게이트웨이 주소와 인증을 갖습니다. 게이트웨이가 아닌 곳에 쓰면 API 키가 나갑니다.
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
        """첫 회의에서 드러나면 그때는 이미 사용자가 기다리고 있습니다."""
        policies = self._policies
        async with build_gateway_client(self._settings, policies) as client:
            await verify_gateway(
                policies.call_sites(), policies.gateway, HttpGatewayEndpoints(client)
            )


def build_gateway_client(settings: LlmSettings, policies: Policies) -> httpx.AsyncClient:
    """기동 검증이 게이트웨이 모델 목록을 읽는 데만 씁니다.

    주소가 없으면 여기서 끊습니다. 모델 이름이 게이트웨이 slug 라, 주소 없이 뜨면 첫 호출에서 404 를 받습니다.
    """
    if not settings.base_url:
        raise ValueError("GATEWAY_BASE_URL이 비었습니다. 게이트웨이 주소가 있어야 기동합니다")
    return httpx.AsyncClient(
        base_url=settings.base_url,
        timeout=policies.gateway.request_timeout_seconds,
        headers={"Authorization": f"Bearer {settings.api_key.get_secret_value()}"},
    )
