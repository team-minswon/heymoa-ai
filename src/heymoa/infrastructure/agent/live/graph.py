from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.exceptions import OutputParserException
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.runnables.config import merge_configs
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from heymoa.application.dto.live_context import validate_snapshot
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.application.policies.nodes import NodeSpec
from heymoa.infrastructure.agent.live.context import build_context
from heymoa.infrastructure.agent.live.render import render_model_input
from heymoa.infrastructure.agent.live.resolve import resolve
from heymoa.infrastructure.agent.live.schema import RawModelOutput
from heymoa.infrastructure.agent.live.shortlist import shortlist
from heymoa.infrastructure.agent.live.state import (
    CONTEXT,
    OUTPUT,
    PROMPT_VERSION,
    RESULT,
    RUN_KEY,
    SHORTLIST,
    SNAPSHOT,
    LiveContextState,
)
from heymoa.infrastructure.config.live_context import configured_model_version
from heymoa.infrastructure.llm.prompts import PromptSource, call_linked

__all__ = ["LiveContextGraph", "build_live_context_graph"]

type LiveContextGraph = CompiledStateGraph[
    LiveContextState, None, LiveContextState, LiveContextState
]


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
    model_callbacks: Callable[[str], list[BaseCallbackHandler]] = lambda _: [],
) -> LiveContextGraph:
    if model_spec.prompt != policy.prompt:
        raise ValueError("model spec과 policy의 prompt가 다릅니다")
    graph = StateGraph(LiveContextState, input_schema=LiveContextState)
    graph.add_node("build-context", _build_context_node(tokenizer, policy))
    graph.add_node("shortlist", _shortlist_node(tokenizer, policy))
    graph.add_node(
        "invoke-model",
        _invoke_model_node(model, prompts, policy, model_callbacks),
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
    graph.add_edge("build-context", "shortlist")
    graph.add_edge("shortlist", "invoke-model")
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


def _shortlist_node(tokenizer: TokenCodec, policy: ClassificationPolicy) -> Any:
    def node(state: LiveContextState) -> LiveContextState:
        return {
            SHORTLIST: shortlist(
                state[SNAPSHOT],
                state[CONTEXT],
                tokenizer,
                policy,
            )
        }

    return node


def _invoke_model_node(
    model: BaseChatModel,
    prompts: PromptSource,
    policy: ClassificationPolicy,
    model_callbacks: Callable[[str], list[BaseCallbackHandler]],
) -> Any:
    async def node(state: LiveContextState, config: RunnableConfig) -> LiveContextState:
        prompt = await prompts.resolve(policy.prompt)
        rendered = render_model_input(state[CONTEXT], state[SHORTLIST])
        response = await call_linked(
            model.with_structured_output(
                RawModelOutput,
                method="function_calling",
                strict=False,
                include_raw=True,
            ),
            prompt,
            [SystemMessage(prompt.text)],
            [],
            [HumanMessage(rendered)],
            _trace(
                prompt.version,
                state[RUN_KEY],
                model_callbacks(state[RUN_KEY]),
                config,
            ),
        )
        return {OUTPUT: _parsed(response), PROMPT_VERSION: prompt.version}

    return node


def _validate_resolve_node(
    *,
    model_version: str,
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> Any:
    def node(state: LiveContextState) -> LiveContextState:
        versions = _Versions(
            model_version=model_version,
            prompt_version=state[PROMPT_VERSION],
            tokenizer_version=tokenizer.version,
            shortlist_version=policy.shortlist_version,
        )
        return {
            RESULT: resolve(
                state[OUTPUT],
                state[SNAPSHOT],
                state[CONTEXT],
                state[SHORTLIST],
                versions,
                tokenizer,
                policy,
            )
        }

    return node


def _parsed(response: Any) -> RawModelOutput:
    parsed = response.get("parsed") if isinstance(response, dict) else None
    if isinstance(parsed, RawModelOutput):
        return parsed
    error = response.get("parsing_error") if isinstance(response, dict) else None
    if isinstance(error, Exception):
        raise error
    raise OutputParserException(f"구조화 출력을 읽지 못했습니다: {type(parsed).__name__}")


def _trace(
    prompt_version: str,
    run_key: str,
    callbacks: list[BaseCallbackHandler],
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
            "callbacks": callbacks,
        },
    )
