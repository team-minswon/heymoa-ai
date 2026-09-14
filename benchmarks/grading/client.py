"""판정자 클라이언트를 세웁니다. **서비스가 나가는 경로를 안 지납니다.**

`ModelRegistry` 를 쓰지 않는 이유가 둘입니다.

- **튜닝 손잡이에서 떼어냅니다**(APP-236). `reasoning_effort` 처럼 우리가 바꿔가며 재는 값이
  자에도 물리면 자와 대상이 함께 움직여서 비교가 무의미해집니다
- **허용 provider 목록을 안 지납니다.** 판정자는 무엇을 재는가에 속하지 서비스가 어디로
  나가는가에 속하지 않습니다. 그 목록은 회의 전사가 나가도 되는 범위라, 다른 family 를 쓰는
  판정자를 위해 넓히면 통제선이 반대로 움직입니다

판정자가 보는 것이 무엇인지(픽스처인지 실데이터인지)는 부르는 쪽이 함께 적습니다.
"""

import httpx
from langchain_openai import ChatOpenAI

__all__ = ["DEFAULT_JUDGE_MODEL", "build_judge_model"]

DEFAULT_JUDGE_MODEL = "google/gemini-2.5-flash"
"""판정자입니다. 대상(OpenAI 계열)과 다른 family 를 씁니다. 앵커 재현을 못 넘으면 바꿉니다."""


def build_judge_model(
    model: str,
    api_key: str,
    base_url: str,
    *,
    timeout_seconds: float,
    max_retries: int | None = None,
    http_async_client: httpx.AsyncClient | None = None,
) -> ChatOpenAI:
    """게이트웨이로 나가되 서비스 쪽 인자를 아무것도 안 싣습니다.

    Args:
        http_async_client: 실험이 계측 transport 를 끼울 자리입니다. 비면 SDK 기본 클라이언트입니다.
    """
    retries = {} if max_retries is None else {"max_retries": max_retries}
    client = {} if http_async_client is None else {"http_async_client": http_async_client}
    return ChatOpenAI(
        model=model,
        api_key=api_key,
        base_url=base_url,
        timeout=timeout_seconds,
        **retries,
        **client,
    )
