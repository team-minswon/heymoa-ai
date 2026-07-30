"""모델 하나를 만드는 법. **provider별 차이가 여기 갇힙니다.**

모델 이름이 provider를 담아서 대부분은 갈라지지 않습니다. 추론 강도처럼 provider마다
이름이 다른 것만 남고, 그것을 여기 모아 둡니다.

`registry.py`와 나눠 둔 이유는 손대는 계기가 다르기 때문입니다. 여기는 provider가
늘거나 그쪽 인자가 바뀔 때, 그쪽은 몇 개를 재사용할지가 바뀔 때입니다.
"""

from langchain_litellm import ChatLiteLLM

from heymoa.application.policies.nodes import NodeSpec

__all__ = ["REQUEST_TIMEOUT_SECONDS", "build"]

REQUEST_TIMEOUT_SECONDS = 120
"""한 호출의 상한입니다. 섹션·턴의 예산은 이것과 별개로 부르는 쪽이 겁니다."""


def build(spec: NodeSpec, api_key: str | None, api_base: str | None) -> ChatLiteLLM:
    """`gpt-5`는 OpenAI, `bedrock/...`은 Bedrock입니다. 이름이 곧 provider입니다."""
    return ChatLiteLLM(
        model=spec.model,
        api_key=api_key,
        api_base=api_base,
        # 추론 강도. OpenAI 계열의 이름이라 그쪽으로만 내려갑니다.
        model_kwargs={"reasoning_effort": spec.effort.value},
        request_timeout=REQUEST_TIMEOUT_SECONDS,
        # 안 켜면 스트리밍 응답에 토큰 사용량이 안 실립니다. 캐시 적중률을 못 보면
        # TTFT 설계 전체가 감시 없이 돕니다.
        stream_usage=True,
    )
