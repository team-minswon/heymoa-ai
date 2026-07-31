"""모델 하나를 만드는 법. provider별 차이가 여기 갇힙니다.

모델 이름이 provider를 담아서 대부분은 갈라지지 않습니다. 추론 강도처럼 provider마다
이름이 다른 것만 여기 모아 둡니다.

`registry.py`와 나눠 둔 것은 손대는 계기가 달라서입니다. 여기는 provider가 늘 때,
그쪽은 몇 개를 재사용할지가 바뀔 때입니다.
"""

from langchain_litellm import ChatLiteLLM

from heymoa.application.policies.nodes import NodeSpec

__all__ = ["REQUEST_TIMEOUT_SECONDS", "build"]

REQUEST_TIMEOUT_SECONDS = 120
"""한 호출의 상한입니다. 섹션과 턴의 예산은 부르는 쪽이 따로 겁니다."""


def build(spec: NodeSpec, api_key: str | None, api_base: str | None) -> ChatLiteLLM:
    """`gpt-5`는 OpenAI, `bedrock/...`은 Bedrock입니다. 이름이 곧 provider입니다."""
    return ChatLiteLLM(
        model=spec.model,
        api_key=api_key,
        api_base=api_base,
        # 추론 강도. OpenAI 계열의 이름이라 그쪽으로만 내려갑니다.
        model_kwargs={"reasoning_effort": spec.effort.value},
        request_timeout=REQUEST_TIMEOUT_SECONDS,
        # **안 켜면 채팅 답이 사용자에게 한 글자도 안 갑니다.** 노드가 `ainvoke`로 부르는데,
        # 이 값이 없으면 모델이 토큰 콜백을 하나도 안 내서 그래프의 messages 스트림이 빕니다.
        # 답은 정상으로 만들어지고 도구도 도는데 화면만 빈 채로 턴이 끝납니다.
        streaming=True,
        # 안 켜면 스트리밍 응답에 토큰 사용량이 안 실립니다. 캐시 적중률이 안 보입니다.
        stream_options={"include_usage": True},
    )
