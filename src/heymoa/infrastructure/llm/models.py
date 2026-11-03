"""게이트웨이 클라이언트 하나를 만듭니다. provider 분기가 없습니다.

모델 이름의 접두사는 **provider 소유자**입니다(`openai/`·`anthropic/`). 어느 클라이언트로
나갈지를 고르는 값이 아닙니다 — 전부 같은 게이트웨이로 나가고, 어느 provider 가 받을지는
허용 목록이 정합니다.

`registry.py`와 나눠 둔 것은 손대는 계기가 달라서입니다. 여기는 호출 인자가 바뀔 때,
그쪽은 몇 개를 재사용할지가 바뀔 때입니다.
"""

from collections.abc import Iterable
from dataclasses import dataclass, fields
from typing import Any, Self

from langchain_core.language_models import BaseChatModel

from heymoa.application.policies.nodes import Capability, NodeSpec
from heymoa.infrastructure.llm.gateway_chat import GatewayChatOpenAI
from heymoa.infrastructure.llm.progress import WatchedChatOpenAI

__all__ = [
    "NO_TRAINING",
    "ClientOptions",
    "build",
    "provider_routing",
    "provider_slug",
    "provider_slugs",
]

NO_TRAINING: dict[str, Any] = {"data_collection": "deny"}
"""모든 게이트웨이 요청의 `provider` 에 싣는 학습 거부 조건입니다(APP-1372).

입출력을 학습에 쓰는 엔드포인트는 뺍니다. 계정 설정에 기대지 않고 요청이 들고 갑니다.

**무보관(`zdr`)은 싣지 않습니다(APP-1481).** 무보관 엔드포인트가 Azure 뿐이라 모든 호출이
Azure 로 몰리고, Azure 콘텐츠 필터가 한국어 회의 전사를 오탐해 실시간 분석 구간이 막혔습니다.
되돌리는 조건: 쓰는 모델에 Azure 밖의 무보관 엔드포인트가 생기면 다시 싣습니다.
"""


@dataclass(frozen=True)
class ClientOptions:
    """이 클라이언트가 어떤 요청을 낼지입니다. **`build` 가 자리에서 읽는 값은 여기가 전부입니다.**

    자리를 통째로 들고 다니지 않는 이유가 이것입니다 — 무엇이 요청을 가르는지가 필드
    목록으로 드러나고, 재사용을 세는 쪽(`registry.py`)이 `cache_key` 로 같은 목록을 봅니다.
    손잡이를 하나 더 달면 캐시도 같이 갈라져서, 요청이 다른 두 자리가 클라이언트 하나를
    나눠 쓰는 일이 생기지 않습니다.
    """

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
        """자리가 정한 것에 부르는 쪽이 정한 것을 얹습니다."""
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
        """요청이 같으면 같은 값입니다.

        목록만 어휘로 모읍니다 — 대소문자와 순서는 나가는 `only` 를 바꾸지 않아서
        같은 클라이언트입니다. 나머지는 값 그대로 세고, 새 필드는 여기 안 적어도 들어옵니다.
        """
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
    """게이트웨이가 표준으로 받는 인자만 싣습니다.

    왜 Responses API이고 왜 상태를 안 남기는지는
    `docs/decisions/2026-08-03-responses-api-without-server-state.md`에 있습니다.

    키나 허용 provider 가 없으면 여기서 끊습니다. 그래프를 기동 때 엮으므로 이 실패는
    부팅 실패입니다. 끊지 않으면 우리가 안 쓰는 이름(`OPENAI_API_KEY`)을 대라는 남의
    오류가 나가거나, 빈 목록이 매 호출 404 로 나갑니다.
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
        # 표면마다 이름이 다릅니다. Responses 본문에서는 `max_output_tokens` 가 됩니다.
        max_tokens=options.output_token_limit,
        # **안 켜면 채팅 답이 사용자에게 한 글자도 안 갑니다.** 노드가 `ainvoke`로 부르는데,
        # 이 값이 없으면 모델이 토큰 콜백을 하나도 안 내서 그래프의 messages 스트림이 빕니다.
        streaming=True,
        use_responses_api=True,
        # 기본값이 환경변수를 읽습니다. 안 적으면 배포 환경마다 응답 content 모양이 갈립니다.
        output_version="responses/v1",
        # **안 적으면 이력이 만료되는 서버 item id를 물어서, 오래된 대화가 매 턴 400이 됩니다.**
        store=False,
        # **`model_kwargs` 가 아니라 `extra_body` 입니다.** 그쪽에 넣으면 SDK 의
        # `create()` 인자가 되어 `TypeError` 로 죽습니다.
        extra_body={"provider": provider_routing(options.providers, options.capabilities)},
        **retries,
        **client,
    )


def provider_routing(
    providers: tuple[str, ...], capabilities: frozenset[Capability]
) -> dict[str, Any]:
    """이 호출이 지나도 되는 범위입니다. **매 요청이 들고 갑니다.**

    기동에서만 보면 실행 중에는 게이트웨이가 자기 판단으로 아무 provider 에나 보냅니다.

    `require_parameters` 는 **자리가 요구하는 기능에서 파생합니다.** 그것은 "요청에 실린
    인자를 전부 신고하는 엔드포인트로만 보내라"라서, 요구한 기능을 못 하는 곳으로 새는
    것을 실행 시점에 막는 유일한 인자입니다. 기동 검증은 그런 엔드포인트가 있다는 것까지만
    봅니다.

    켜지 않는 자리가 둘입니다.

    - **도구를 요구하는 자리.** `parallel_tool_calls` 를 신고하는 모델이 396개 중 5개뿐이라
      켜면 매칭이 0 이고 채팅이 매 턴 404 입니다
    - **요구가 아예 없는 자리(임베딩).** 보장할 기능이 없어 라우팅만 좁힙니다

    `order` 는 정책에 적은 순서입니다. 없으면 게이트웨이가 단가·가용성으로 나눠 보내서, 앞에 적은
    provider 가 막혀도 뒤로 넘어가지 않거나 반대로 뒤가 주로 받게 됩니다.

    학습 거부 조건(`NO_TRAINING`)은 자리와 상관없이 늘 싣습니다.
    """
    slugs = [provider_slug(name) for name in providers]
    routing: dict[str, Any] = {"only": slugs, "order": slugs, **NO_TRAINING}
    if capabilities and Capability.TOOLS not in capabilities:
        routing["require_parameters"] = True
    return routing


def provider_slug(name: str) -> str:
    """게이트웨이가 라우팅에 쓰는 어휘 하나입니다.

    같은 provider 를 게이트웨이가 두 벌로 부릅니다 — 엔드포인트 목록은 신고 이름
    (`Amazon Bedrock`)이고 라우팅은 슬러그(`amazon-bedrock`)입니다. 설정에 어느 쪽을
    적어도 기동 검증과 요청이 같은 값을 보게 여기로 모읍니다.
    """
    return "-".join(name.strip().lower().split())


def provider_slugs(names: Iterable[str]) -> frozenset[str]:
    """여러 이름을 한 어휘로 모읍니다. 비교하는 쪽이 씁니다."""
    return frozenset(provider_slug(name) for name in names)
