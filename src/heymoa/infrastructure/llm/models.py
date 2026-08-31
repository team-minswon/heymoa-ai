"""게이트웨이 클라이언트 하나를 만듭니다. provider 분기가 없습니다.

모델 이름의 접두사는 **provider 소유자**입니다(`openai/`·`anthropic/`). 어느 클라이언트로
나갈지를 고르는 값이 아닙니다 — 전부 같은 게이트웨이로 나가고, 어느 provider 가 받을지는
허용 목록이 정합니다.

`registry.py`와 나눠 둔 것은 손대는 계기가 달라서입니다. 여기는 호출 인자가 바뀔 때,
그쪽은 몇 개를 재사용할지가 바뀔 때입니다.
"""

from langchain_core.language_models import BaseChatModel
from langchain_openai import ChatOpenAI

from heymoa.application.policies.nodes import NodeSpec

__all__ = ["build"]


def build(
    spec: NodeSpec,
    api_key: str,
    base_url: str,
    *,
    timeout_seconds: float,
    max_retries: int | None = None,
    output_token_limit: int | None = None,
) -> BaseChatModel:
    """게이트웨이가 표준으로 받는 인자만 싣습니다.

    왜 Responses API이고 왜 상태를 안 남기는지는
    `docs/decisions/2026-08-03-responses-api-without-server-state.md`에 있습니다.

    키가 없으면 여기서 끊습니다. 그래프를 기동 때 엮으므로 이 실패는 부팅 실패입니다.
    끊지 않으면 우리가 안 쓰는 이름(`OPENAI_API_KEY`)을 대라는 남의 오류가 나갑니다.
    """
    if not api_key:
        raise ValueError("LLM_API_KEY가 비었습니다. 게이트웨이 클라이언트를 만들 수 없습니다")
    retries = {} if max_retries is None else {"max_retries": max_retries}
    return ChatOpenAI(
        model=spec.model,
        api_key=api_key,
        base_url=base_url,
        reasoning_effort=spec.effort.value,
        timeout=timeout_seconds,
        # 표면마다 이름이 다릅니다. Responses 본문에서는 `max_output_tokens` 가 됩니다.
        max_tokens=output_token_limit,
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
