"""판정자 클라이언트를 세우는 자리입니다. **서비스가 나가는 경로를 안 지납니다.**

`ModelRegistry`(=`models.build`)를 쓰지 않는 이유가 둘입니다.

- **튜닝 손잡이에서 떼어냅니다**(APP-236). `reasoning_effort`처럼 우리가 바꿔가며 재는
  값이 자에도 물리면 자와 대상이 함께 움직여서 비교가 무의미해집니다
- **허용 provider 목록을 안 지납니다.** 판정자는 무엇을 재는가에 속하지 서비스가 어디로
  나가는가에 속하지 않습니다. 그 목록은 회의 전사가 나가도 되는 범위라, 다른 family를
  쓰는 판정자를 위해 넓히면 통제선이 반대로 움직입니다

판정자가 보는 것이 무엇인지(픽스처인지 실데이터인지)는 부르는 쪽이 함께 적습니다.
여기에 실데이터를 물리려면 위 둘째 줄을 먼저 다시 봐야 합니다.
"""

from langchain_openai import ChatOpenAI

__all__ = ["build_judge_model"]


def build_judge_model(
    model: str,
    api_key: str,
    base_url: str,
    *,
    timeout_seconds: float,
    max_retries: int | None = None,
) -> ChatOpenAI:
    """게이트웨이로 나가되 서비스 쪽 인자를 아무것도 안 싣습니다."""
    retries = {} if max_retries is None else {"max_retries": max_retries}
    return ChatOpenAI(
        model=model,
        api_key=api_key,
        base_url=base_url,
        timeout=timeout_seconds,
        **retries,
    )
