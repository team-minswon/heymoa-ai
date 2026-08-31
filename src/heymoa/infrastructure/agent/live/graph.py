"""live 그래프. 4노드 · 모델 호출 하나.

    START → build-context → retrieve → invoke-model → validate-resolve → END

호출을 둘로 가른 판(detect → link)을 되돌린 것입니다. 가른 판이 산 것은 빈 cycle(실측 62%)
에서 후보 12개(~1,500 tok)를 안 싣는 것이었고, 낸 대가는 **productive cycle 의 왕복 하나**
였습니다. 정작 카드가 뜨는 cycle 이 느려집니다.

단일 호출로 돌아오면서 **고정 prefix 가 통째로 캐시됩니다.** 스키마를 상수로 만들었기
때문입니다 — 프롬프트와 스키마를 합쳐 1,700 tok 남짓이 매 cycle 할인가로 나갑니다. 가른
판에서는 link 의 고정분이 813 이라 최소 단위 1,024 에 못 미쳐 영영 캐시를 못 샀습니다.

두 판의 실측 비교는 `.worktrees/measure` 가 고정한 회차에 있습니다.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.exceptions import OutputParserException
from langchain_core.language_models import BaseChatModel
from langchain_core.runnables import RunnableConfig
from langchain_core.runnables.config import merge_configs
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from heymoa.application.dto.live_context import validate_snapshot
from heymoa.application.interfaces.context_index import ShortlistIndex, ShortlistProbe
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.application.policies.nodes import NodeSpec
from heymoa.infrastructure.agent.live.contract.invoke import cache_key, invoke_json
from heymoa.infrastructure.agent.live.contract.output import (
    RawOutput,
    live_output_schema,
    parse_output,
)
from heymoa.infrastructure.agent.live.contract.project import project
from heymoa.infrastructure.agent.live.inputs.context import build_context
from heymoa.infrastructure.agent.live.inputs.render import open_slots, render_model_input
from heymoa.infrastructure.agent.live.inputs.retrieve import retrieval_query, retrieve
from heymoa.infrastructure.agent.live.inputs.vectors import QueryVectors
from heymoa.infrastructure.agent.live.reading.resolve import resolve
from heymoa.infrastructure.agent.live.state import (
    CONTEXT,
    OUTPUT,
    PROJECTED,
    PROMPT_VERSION,
    RESULT,
    RETRIEVED,
    RUN_KEY,
    SNAPSHOT,
    LiveContextState,
)
from heymoa.infrastructure.llm.prompts import PromptSource
from heymoa.infrastructure.policies.live import configured_model_version

__all__ = ["LiveContextGraph", "build_live_context_graph"]

type LiveContextGraph = CompiledStateGraph[
    LiveContextState, None, LiveContextState, LiveContextState
]
type ModelCallbacks = Callable[[str, str], list[BaseCallbackHandler]]
"""(run_key, model_version) 입니다."""


@dataclass(frozen=True, slots=True)
class _Versions:
    model_version: str
    prompt_version: str
    tokenizer_version: str
    shortlist_version: str


def build_live_context_graph(
    model: BaseChatModel,
    prompts: PromptSource,
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
    model_spec: NodeSpec,
    index: ShortlistIndex,
    model_callbacks: ModelCallbacks = lambda _run, _version: [],
    vectors: QueryVectors | None = None,
) -> LiveContextGraph:
    if model_spec.prompt != policy.prompt:
        raise ValueError("model spec과 policy의 prompt가 다릅니다")
    graph = StateGraph(LiveContextState, input_schema=LiveContextState)
    graph.add_node("build-context", _build_context_node(tokenizer, policy))
    graph.add_node("retrieve", _retrieve_node(tokenizer, policy, index, vectors))
    graph.add_node(
        "invoke-model",
        _invoke_model_node(model, model_spec, prompts, policy, model_callbacks),
    )
    graph.add_node(
        "validate-resolve",
        _validate_resolve_node(
            model_version=configured_model_version(model_spec),
            tokenizer=tokenizer,
            policy=policy,
        ),
    )
    graph.add_edge(START, "build-context")
    graph.add_edge("build-context", "retrieve")
    graph.add_edge("retrieve", "invoke-model")
    graph.add_edge("invoke-model", "validate-resolve")
    graph.add_edge("validate-resolve", END)
    return graph.compile()


def _build_context_node(tokenizer: TokenCodec, policy: ClassificationPolicy) -> Any:
    def node(state: LiveContextState) -> LiveContextState:
        validate_snapshot(state[SNAPSHOT], tokenizer)
        return {
            CONTEXT: build_context(
                state[SNAPSHOT],
                tokenizer,
                max_window_tokens=policy.max_window_tokens,
            )
        }

    return node


def _retrieve_node(
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
    index: ShortlistIndex,
    vectors: QueryVectors | None,
) -> Any:
    """세 축을 색인에 묻고 순위만 여기서 합칩니다.

    **색인 조회 실패를 삼키지 않습니다.** 세 축이 전부 같은 DB 에 있어서, 여기가 죽으면
    shortlist 가 통째로 비어 모델이 CREATE 밖에 못 합니다. 그 상태를 성공한 cycle 로
    보고하면 near-duplicate 가 조용히 쌓입니다 — 원장(`live_context_*`)이 이미 같은 DB 라
    새로 생기는 실패 모드도 아닙니다.
    """

    async def node(state: LiveContextState) -> LiveContextState:
        snapshot = state[SNAPSHOT]
        context = state[CONTEXT]
        query = retrieval_query(context.window_texts, context.batch_texts, policy.retrieval_scope)
        embedding = await vectors.build(query) if vectors is not None else None
        measured = await index.measure(ShortlistProbe(snapshot.note_id, query, embedding))
        return {RETRIEVED: retrieve(snapshot, measured, tokenizer, policy)}

    return node


def _invoke_model_node(
    model: BaseChatModel,
    spec: NodeSpec,
    prompts: PromptSource,
    policy: ClassificationPolicy,
    model_callbacks: ModelCallbacks,
) -> Any:
    async def node(state: LiveContextState, config: RunnableConfig) -> LiveContextState:
        prompt = await prompts.resolve(policy.prompt)
        version = configured_model_version(spec)
        response = await invoke_json(
            model,
            prompt=prompt,
            rendered=render_model_input(state[CONTEXT], open_slots(state[RETRIEVED])),
            # 인자가 정책 상수뿐입니다 — 그래서 이 스키마는 **모든 cycle 에서 같습니다.**
            schema=live_output_schema(
                policy.max_batch_lines, policy.max_shortlist_items, policy.max_deltas
            ),
            key=cache_key("context", version, prompt.version, state[SNAPSHOT].note_id),
            config=_trace(prompt.version, state[RUN_KEY], version, model_callbacks, config),
        )
        return {
            OUTPUT: parse_output(_parsed(response)),
            PROMPT_VERSION: prompt.version,
        }

    return node


def _validate_resolve_node(
    *,
    model_version: str,
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> Any:
    def node(state: LiveContextState) -> LiveContextState:
        retrieved = state[RETRIEVED]
        slots = open_slots(retrieved)
        projected = project(
            state[OUTPUT],
            slots,
            {head.ordinal: head for head in retrieved.heads},
            len(state[CONTEXT].window_texts),
        )
        versions = _Versions(
            model_version=model_version,
            prompt_version=state[PROMPT_VERSION],
            tokenizer_version=tokenizer.version,
            shortlist_version=policy.shortlist_version,
        )
        return {
            PROJECTED: projected,
            RESULT: resolve(
                projected,
                state[SNAPSHOT],
                state[CONTEXT],
                retrieved,
                versions,
                tokenizer,
                policy,
            ),
        }

    return node


def _parsed(response: Any) -> RawOutput:
    parsed = response.get("parsed") if isinstance(response, dict) else None
    if isinstance(parsed, RawOutput):
        return parsed
    if isinstance(parsed, dict):
        return RawOutput.model_validate(parsed)
    error = response.get("parsing_error") if isinstance(response, dict) else None
    if isinstance(error, Exception):
        raise error
    raise OutputParserException(f"구조화 출력을 읽지 못했습니다: {type(parsed).__name__}")


def _trace(
    prompt_version: str,
    run_key: str,
    model_version: str,
    model_callbacks: ModelCallbacks,
    inherited: RunnableConfig,
) -> RunnableConfig:
    return merge_configs(
        inherited,
        {
            "run_name": "classify-live-context",
            "metadata": {
                "feature": "live_context_classifier",
                "prompt_version": prompt_version,
                "run_key": run_key,
            },
            "tags": ["live-context-classifier"],
            "callbacks": model_callbacks(run_key, model_version),
        },
    )
