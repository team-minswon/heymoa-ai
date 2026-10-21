"""live 전용 모델 호출입니다. agent 쪽 `call_linked` 를 쓰지 않습니다.

`call_linked` 의 슬롯은 무엇마다 바뀌느냐로 셋입니다 — 배포마다(`Stable`) / 실행마다
(`PerRun`) / 턴마다(이력). live 는 가운데도 이력도 없어서 빈 배열과 스냅샷 한 장을 이력
슬롯에 넣어 통과시키고 있었습니다. 나머지 세 호출부는 진짜 대화형이고 live 만 그렇지 않습니다.

**그 재사용이 실제로 해를 끼쳤습니다.** `caching.py` 는 통째로 *메시지 순서*에 대한 모듈인데,
live 의 캐시가 안 걸린 원인은 메시지 순서가 아니라 **매 cycle 바뀌는 출력 스키마**였습니다.
순서는 이미 맞아 있었습니다. 캐싱이라 이름 붙은 것을 통과시키고 있으니 캐싱은 처리된 것으로
넘어갔고, 628 호출 전부 `cacheReadTokens: 0` 인 것을 직접 재보기 전까지 몰랐습니다.

live 의 메시지는 지시와 입력 둘뿐이라 고를 순서가 없습니다. 여기서 캐시는 스키마의 문제입니다.

Responses API 에서 구조화 출력은 tool 이 아니라 `text.format` 으로 나갑니다. 출력 모양이 하나뿐
이고 모델이 고를 여지가 없으므로 함수 호출 봉투를 씌울 이유가 없습니다 — provider 가 그것을
말하는 자리를 따로 갖고 있습니다.
"""

from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import Runnable, RunnableConfig

from heymoa.infrastructure.llm.prompts import ResolvedPrompt, with_prompt_metadata

__all__ = ["invoke_json", "bind_structured_output"]


def bind_structured_output(
    model: BaseChatModel, schema: dict[str, Any], key: str
) -> Runnable[Any, Any]:
    """스키마와 캐시 키를 **한 bind 에** 묶습니다.

    **`model.bind(prompt_cache_key=...).with_structured_output(...)` 로 쓰면 안 됩니다.**
    `with_structured_output` 은 binding 을 뚫고 밑의 모델에서 돌기 때문에 바깥 bind 의
    kwargs 를 통째로 버립니다. 오류도 경고도 없이 버립니다.

    실측에서 정확히 그 모양으로 628 호출을 돌렸는데 키가 프로세스를 나간 적이 없었고,
    `cacheReadTokens` 가 전부 0 인 것을 그때는 prefix 탓으로만 읽었습니다. 원인이 둘이었고
    하나는 이것이었습니다.

    조용히 실패하는 배선이라 여기로 빼 둡니다 — payload 에 `prompt_cache_key` 가 실리는지를
    직접 볼 수 있어야 합니다.
    """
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
    """지시 → 입력 순으로 두 장을 보냅니다. 스키마는 `text.format` 으로 나갑니다.

    메시지 인스턴스로 보내므로 전사에 섞인 `{}` 를 변수로 오해하지 않습니다.
    """
    bound = bind_structured_output(model, schema, key)
    messages = [SystemMessage(prompt.text), HumanMessage(rendered)]
    return await bound.ainvoke(messages, config=with_prompt_metadata(config, prompt))
