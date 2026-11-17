"""실시간 lane 전용 모델 호출입니다."""

from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import Runnable, RunnableConfig

from heymoa.infrastructure.llm.prompts.source import ResolvedPrompt, with_prompt_metadata

__all__ = ["invoke_json", "bind_structured_output"]


def bind_structured_output(
    model: BaseChatModel, schema: dict[str, Any], key: str
) -> Runnable[Any, Any]:
    """스키마와 캐시 키를 한 bind 에 묶습니다."""
    return model.with_structured_output(
        schema,
        method="json_schema",
        strict=True,
        include_raw=True,
        prompt_cache_key=key,
    )


async def invoke_json(
    model: BaseChatModel,
    *,
    prompt: ResolvedPrompt,
    rendered: str,
    schema: dict[str, Any],
    key: str,
    config: RunnableConfig,
) -> Any:
    """지시와 입력 두 메시지를 보내고 구조화 출력을 받습니다. 스키마는 `text.format` 으로 나갑니다."""
    bound = bind_structured_output(model, schema, key)
    messages = [SystemMessage(prompt.text), HumanMessage(rendered)]
    return await bound.ainvoke(messages, config=with_prompt_metadata(config, prompt))
