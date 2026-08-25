"""모델 하나를 만드는 법. provider별 차이가 여기 갇힙니다.

모델 이름이 provider를 담습니다. `bedrock/...`은 litellm을 거쳐 Chat Completions로
나가고, 나머지는 OpenAI Responses API로 나갑니다. 인자 이름이 갈래마다 달라서 여기
말고는 어디에도 안 적습니다.

`registry.py`와 나눠 둔 것은 손대는 계기가 달라서입니다. 여기는 provider가 늘 때,
그쪽은 몇 개를 재사용할지가 바뀔 때입니다.
"""

from langchain_core.language_models import BaseChatModel
from langchain_litellm import ChatLiteLLM
from langchain_openai import ChatOpenAI

from heymoa.application.policies.nodes import NodeSpec

__all__ = ["BEDROCK_PREFIX", "REQUEST_TIMEOUT_SECONDS", "build"]

REQUEST_TIMEOUT_SECONDS = 120
"""한 호출의 상한입니다. 섹션과 턴의 예산은 부르는 쪽이 따로 겁니다."""

BEDROCK_PREFIX = "bedrock/"


def build(
    spec: NodeSpec,
    api_key: str | None,
    api_base: str | None,
    *,
    max_retries: int | None = None,
    max_completion_tokens: int | None = None,
    service_tier: str | None = None,
) -> BaseChatModel:
    """`gpt-5`는 OpenAI, `bedrock/...`은 Bedrock입니다. 이름이 곧 provider입니다."""
    if spec.model.startswith(BEDROCK_PREFIX):
        if service_tier is not None:
            raise ValueError("service_tier는 OpenAI 모델에만 쓸 수 있습니다")
        return _bedrock(spec, api_key, api_base, max_retries)
    return _openai(spec, api_key, api_base, max_retries, max_completion_tokens, service_tier)


def _openai(
    spec: NodeSpec,
    api_key: str | None,
    api_base: str | None,
    max_retries: int | None,
    max_completion_tokens: int | None,
    service_tier: str | None,
) -> ChatOpenAI:
    """도구를 붙인 채로 최신 모델을 씁니다.

    왜 Responses API이고 왜 상태를 안 남기는지는
    `docs/decisions/2026-08-03-responses-api-without-server-state.md`에 있습니다.

    **`stream_options`를 여기 넣지 마세요.** 이 경로가 안 쓰는 인자인데 그대로 payload에
    실려 나갑니다.

    키가 없으면 여기서 끊습니다. 그래프를 기동 때 엮으므로 이 실패는 부팅 실패입니다.
    끊지 않으면 우리가 안 쓰는 이름(`OPENAI_API_KEY`)을 대라는 남의 오류가 나갑니다.
    """
    if not api_key:
        raise ValueError("LLM_API_KEY가 비었습니다. OpenAI 모델을 만들 수 없습니다")
    retries = {} if max_retries is None else {"max_retries": max_retries}
    return ChatOpenAI(
        model=spec.model,
        api_key=api_key,
        base_url=api_base,
        reasoning_effort=spec.effort.value,
        timeout=REQUEST_TIMEOUT_SECONDS,
        max_completion_tokens=max_completion_tokens,
        service_tier=service_tier,
        # **안 켜면 채팅 답이 사용자에게 한 글자도 안 갑니다.** 노드가 `ainvoke`로 부르는데,
        # 이 값이 없으면 모델이 토큰 콜백을 하나도 안 내서 그래프의 messages 스트림이 빕니다.
        streaming=True,
        use_responses_api=True,
        # 기본값이 환경변수를 읽습니다. 안 적으면 배포 환경마다 응답 content 모양이 갈립니다.
        output_version="responses/v1",
        # **안 적으면 이력이 만료되는 서버 item id를 물어서, 오래된 대화가 매 턴 400이 됩니다.**
        store=False,
        **retries,
    )


def _bedrock(
    spec: NodeSpec,
    api_key: str | None,
    api_base: str | None,
    max_retries: int | None,
) -> ChatLiteLLM:
    retries = {} if max_retries is None else {"max_retries": max_retries}
    return ChatLiteLLM(
        model=spec.model,
        api_key=api_key,
        api_base=api_base,
        # 추론 강도. OpenAI 계열의 이름이라 그쪽으로만 내려갑니다.
        model_kwargs={"reasoning_effort": spec.effort.value},
        request_timeout=REQUEST_TIMEOUT_SECONDS,
        # 위와 같은 이유입니다. 안 켜면 화면만 빈 채로 턴이 끝납니다.
        streaming=True,
        # 안 켜면 스트리밍 응답에 토큰 사용량이 안 실립니다. 캐시 적중률이 안 보입니다.
        stream_options={"include_usage": True},
        **retries,
    )
