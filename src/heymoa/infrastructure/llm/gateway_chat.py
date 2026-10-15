"""게이트웨이 채팅 모델입니다. 호출이 취소되면 그 사실을 콜백에 알립니다.

LangChain 의 `agenerate` 는 호출을 `gather` 로 감싸고 그 결과를 돌며 오류 콜백을 부르는데, 바깥 작업이 취소되면
`gather` 가 먼저 취소를 올려 그 순회가 돌지 않습니다. 그래서 취소된 호출에는 끝 콜백도 오류 콜백도 오지 않습니다.
취소는 `gather` 가 이 자리에 전달하므로 여기서 오류 콜백을 부릅니다. 이미 콜백을 받은 경로가 한 번 더 부르는
것은 기록기가 걸러냅니다.
"""

import asyncio
from typing import Any

from langchain_core.callbacks import AsyncCallbackManagerForLLMRun
from langchain_core.messages import BaseMessage
from langchain_core.outputs import ChatResult, LLMResult
from langchain_openai import ChatOpenAI

__all__ = ["GatewayChatOpenAI"]


class GatewayChatOpenAI(ChatOpenAI):
    async def _agenerate_with_cache(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        try:
            return await super()._agenerate_with_cache(messages, stop, run_manager, **kwargs)
        except asyncio.CancelledError as error:
            if run_manager is not None:
                await run_manager.on_llm_error(error, response=LLMResult(generations=[]))
            raise
