"""명제 판정 제공자입니다. 회의 본문이 나가므로 스위치가 꺼져 있으면 열지 않습니다."""

from contextlib import AsyncExitStack
from urllib.parse import urlsplit

import httpx

from heymoa.infrastructure.config.settings import LlmSettings
from heymoa.infrastructure.connections import Connection
from heymoa.infrastructure.policies.loading import Policies

__all__ = ["JudgeConnection", "build_judge_client"]


class JudgeConnection(Connection):
    """실시간 cycle 과 색인 작업이 나눠 씁니다. 꺼져 있으면 `client` 가 None 입니다."""

    client: httpx.AsyncClient | None

    def __init__(self, settings: LlmSettings, policies: Policies) -> None:
        self._settings = settings
        self._policies = policies

    async def open(self, stack: AsyncExitStack) -> None:
        self.client = build_judge_client(self._settings, self._policies)
        if self.client is not None:
            await stack.enter_async_context(self.client)


def build_judge_client(settings: LlmSettings, policies: Policies) -> httpx.AsyncClient | None:
    if not policies.lane.judge_enabled:
        return None
    origin = urlsplit(settings.base_url)
    return httpx.AsyncClient(
        base_url=f"{origin.scheme}://{origin.netloc}",
        headers={"Authorization": f"Bearer {settings.api_key.get_secret_value()}"},
    )
