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
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import Runnable, RunnableConfig

from heymoa.application.identifiers.tsid import Tsid
from heymoa.infrastructure.llm.prompts import ResolvedPrompt

__all__ = ["cache_key", "invoke_json", "bind_structured_output"]


MAX_CACHE_KEY = 64
"""provider 상한입니다. 넘으면 400 이고 회차 전체가 죽습니다.

`ResolvedPrompt.version` 이 `sha256:` + 64 hex 라 그대로 쓰면 71자이고, 접두사와 note id 를
더하면 97자가 됩니다. 실측에서 332 호출이 전부 이 400 이었습니다.
"""

_VERSION_CHARS = 8
"""프롬프트 지문에서 쓰는 자릿수입니다.

키는 캐시를 **가르기만** 하면 되고 무결성을 증명할 필요가 없습니다. 8 자리면 프롬프트가
바뀌었을 때 옛 캐시를 안 물기에 충분합니다.
"""


def cache_key(call: str, model_version: str, prompt_version: str, note_id: Tsid) -> str:
    """같은 prefix 를 쓰는 요청을 같은 캐시로 보냅니다.

    키는 **라우팅**이고 적중은 prefix 일치입니다. 둘 다 있어야 걸립니다 — 키가 없으면 요청이
    서로 다른 기계로 흩어져 prefix 가 같아도 못 쓰고, prefix 가 흔들리면 키가 같아도 못 씁니다.

    회의 단위로 가릅니다. provider 권고가 키당 분당 15 요청인데 회의 하나는 15초에 한 cycle
    이라 4 rpm 입니다. `call` 을 섞는 것은 detect 와 link 의 prefix 가 서로 다르기 때문이고,
    프롬프트 지문을 섞는 것은 프롬프트가 바뀌면 옛 캐시를 물지 않게 하기 위해서입니다.

    **모델 버전도 섞습니다.** `reasoning.effort` 는 요청 설정이고 요청 설정은 캐시 prefix 에
    들어갑니다 — 강도가 다르면 prefix 가 다릅니다. 그런데 키가 같으면 같은 캐시로 라우팅되어
    강도만 다른 두 배포(또는 두 측정 팔)가 서로의 자리를 놓고 다툽니다.
    """
    digest = prompt_version.rsplit(":", 1)[-1][:_VERSION_CHARS]
    tier = model_version.rsplit("/", 1)[-1]
    key = f"live-{call}:{tier}:{digest}:{note_id.to_string()}"
    # 자르는 것이 400 보다 낫습니다 — 키가 겹쳐도 최악이 캐시 미스인데, 400 은 cycle 을 죽입니다.
    return key[:MAX_CACHE_KEY]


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

    `from_template` 이 아니라 메시지 인스턴스를 쓰는 이유는 둘입니다 — `from_template` 이
    과거 Langfuse 링크를 깨뜨린 이력이 있고(langfuse#5374), 메시지 인스턴스는 전사에 섞인
    `{}` 를 변수로 오해하지 않습니다.
    """
    bound = bind_structured_output(model, schema, key)
    messages = [SystemMessage(prompt.text), HumanMessage(rendered)]
    if prompt.langfuse_prompt is None:
        return await bound.ainvoke(messages, config=config)
    # 링크는 template 의 `on_chain_start` 에서만 등록됩니다. 모델 config 의 metadata 로
    # 넣으면 벗겨집니다.
    template = ChatPromptTemplate.from_messages(messages)
    template.metadata = {"langfuse_prompt": prompt.langfuse_prompt}
    return await (template | bound).ainvoke({}, config=config)
