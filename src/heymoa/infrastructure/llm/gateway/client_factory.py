"""게이트웨이 채팅 클라이언트 하나를 만듭니다."""

from collections.abc import Iterable
from dataclasses import dataclass, fields
from typing import Any, Self

from langchain_core.language_models import BaseChatModel

from heymoa.application.policies.nodes import Capability, NodeSpec
from heymoa.infrastructure.llm.gateway.chat import GatewayChatOpenAI
from heymoa.infrastructure.llm.gateway.progress import WatchedChatOpenAI

__all__ = [
    "NO_TRAINING",
    "ClientOptions",
    "build",
    "provider_routing",
    "provider_slug",
    "provider_slugs",
]

NO_TRAINING: dict[str, Any] = {"data_collection": "deny"}
"""모든 게이트웨이 요청의 `provider` 에 싣는 학습 거부 조건입니다."""


@dataclass(frozen=True)
class ClientOptions:
    """이 클라이언트가 낼 요청을 정하는 값입니다. `build` 가 자리에서 읽는 값은 이것이 전부입니다."""

    model: str
    effort: str
    capabilities: frozenset[Capability]
    providers: tuple[str, ...]
    max_retries: int | None = None
    output_token_limit: int | None = None
    watch_progress: bool = False

    @classmethod
    def of(
        cls,
        spec: NodeSpec,
        providers: tuple[str, ...],
        *,
        max_retries: int | None = None,
        output_token_limit: int | None = None,
        watch_progress: bool = False,
    ) -> Self:
        """자리가 정한 값에 부르는 쪽이 정한 값을 얹습니다."""
        return cls(
            model=spec.model,
            effort=spec.effort.value,
            capabilities=spec.required_capabilities(),
            providers=providers,
            max_retries=max_retries,
            output_token_limit=output_token_limit,
            watch_progress=watch_progress,
        )

    @property
    def cache_key(self) -> tuple[object, ...]:
        """요청이 같으면 같은 값을 돌려줍니다."""
        rest = tuple(
            getattr(self, field.name) for field in fields(self) if field.name != "providers"
        )
        return (provider_slugs(self.providers), *rest)


def build(
    options: ClientOptions,
    api_key: str,
    base_url: str,
    *,
    timeout_seconds: float,
    **client: Any,
) -> BaseChatModel:
    """게이트웨이가 표준으로 받는 인자만 실어 클라이언트를 만듭니다.

    Raises:
        ValueError: API 키나 허용 provider 목록이 비었을 때 던집니다.
    """
    if not api_key:
        raise ValueError("LLM_API_KEY가 비었습니다. 게이트웨이 클라이언트를 만들 수 없습니다")
    if not options.providers:
        raise ValueError("허용 provider 목록이 비었습니다. 모델 클라이언트를 만들 수 없습니다")
    retries = {} if options.max_retries is None else {"max_retries": options.max_retries}
    client_class = WatchedChatOpenAI if options.watch_progress else GatewayChatOpenAI
    return client_class(
        model=options.model,
        api_key=api_key,
        base_url=base_url,
        reasoning_effort=options.effort,
        timeout=timeout_seconds,
        max_tokens=options.output_token_limit,
        streaming=True,
        use_responses_api=True,
        output_version="responses/v1",
        store=False,
        extra_body={"provider": provider_routing(options.providers, options.capabilities)},
        **retries,
        **client,
    )


def provider_routing(
    providers: tuple[str, ...], capabilities: frozenset[Capability]
) -> dict[str, Any]:
    """이 호출이 지나도 되는 provider 범위를 돌려줍니다. 매 요청이 들고 갑니다."""
    slugs = [provider_slug(name) for name in providers]
    routing: dict[str, Any] = {"only": slugs, "order": slugs, **NO_TRAINING}
    if capabilities and Capability.TOOLS not in capabilities:
        routing["require_parameters"] = True
    return routing


def provider_slug(name: str) -> str:
    """provider 이름을 게이트웨이 라우팅 슬러그로 바꿉니다."""
    return "-".join(name.strip().lower().split())


def provider_slugs(names: Iterable[str]) -> frozenset[str]:
    """여러 provider 이름을 라우팅 슬러그로 바꿉니다."""
    return frozenset(provider_slug(name) for name in names)
