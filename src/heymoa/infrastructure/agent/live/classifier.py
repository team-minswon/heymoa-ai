import time
from collections.abc import Callable, Mapping
from dataclasses import replace
from typing import Any, cast
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.callbacks.manager import AsyncCallbackManager
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage
from langchain_core.outputs import LLMResult
from langchain_core.runnables import RunnableConfig
from langchain_core.runnables.config import set_config_context
from langchain_core.runnables.utils import coro_with_context

from heymoa.application.dto.live_context import ClassificationResult, ClassificationSnapshot
from heymoa.application.dto.snapshot_validation import SnapshotValidationError
from heymoa.application.interfaces.context_index import ShortlistIndex
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.live.errors import (
    LiveAuthError,
    LiveContractError,
    LiveRetryableError,
)
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.application.policies.nodes import Effort, NodeSpec
from heymoa.infrastructure.agent.live.graph import build_live_context_graph
from heymoa.infrastructure.agent.live.inputs.vectors import QueryVectors
from heymoa.infrastructure.agent.live.state import RESULT, RUN_KEY, SNAPSHOT
from heymoa.infrastructure.llm.failures import (
    is_llm_auth_failure,
    is_retryable_llm_failure,
)
from heymoa.infrastructure.llm.prompts import PromptSource
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec
from heymoa.infrastructure.observability import Callbacks
from heymoa.infrastructure.observability.live_classifier import LiveClassifierObserver
from heymoa.infrastructure.policies.live import (
    LIVE_CONTEXT_NODE,
    LIVE_MAX_COMPLETION_TOKENS,
    LIVE_SERVICE_TIER,
)

__all__ = ["LiveContextClassifier", "build_live_context_classifier"]


class LiveContextClassifier(ContextClassifier):
    def __init__(
        self,
        model: BaseChatModel,
        model_spec: NodeSpec,
        prompts: PromptSource,
        tokenizer: TokenCodec,
        policy: ClassificationPolicy,
        callbacks: Callbacks = list,
        *,
        index: ShortlistIndex,
        model_observer: LiveClassifierObserver | None = None,
        monotonic: Callable[[], float] = time.perf_counter,
        vectors: QueryVectors | None = None,
    ) -> None:
        self._model_observer = model_observer or LiveClassifierObserver()
        self._monotonic = monotonic
        self._graph = build_live_context_graph(
            model,
            prompts,
            tokenizer,
            policy,
            model_spec,
            index,
            self._model_callbacks,
            vectors=vectors,
        )
        self._callbacks = callbacks

    async def classify(
        self, snapshot: ClassificationSnapshot, *, run_key: str
    ) -> ClassificationResult:
        handlers = self._callbacks()
        manager = AsyncCallbackManager(list(handlers), list(handlers))
        config: RunnableConfig = {"callbacks": manager}
        started = self._monotonic()
        try:
            with set_config_context(config) as context:
                state = await coro_with_context(
                    self._graph.ainvoke(
                        {SNAPSHOT: snapshot, RUN_KEY: run_key},
                        config=config,
                    ),
                    context,
                )
        except SnapshotValidationError as error:
            raise LiveContractError("snapshot 계약 검증에 실패했습니다") from error
        except Exception as error:
            if is_retryable_llm_failure(error):
                raise LiveRetryableError("분류 모델 호출을 다시 시도해야 합니다") from error
            if is_llm_auth_failure(error):
                raise LiveAuthError("분류 모델 자격 증명이 거부됐습니다") from error
            raise
        result = cast(ClassificationResult, state[RESULT])
        self._model_observer.classified(
            run_key=run_key,
            result=result,
            elapsed_ms=max(0, round((self._monotonic() - started) * 1000)),
        )
        return result

    def _model_callbacks(self, run_key: str, model_version: str) -> list[BaseCallbackHandler]:
        """호출이 하나라 `call` 은 상수입니다.

        관측자 서명에서 빼지 않습니다. 호출을 다시 가르는 안이 살아 있고, 뺐다가 되돌리면
        그동안의 지표가 갈래 없이 쌓여 비교가 끊깁니다.
        """
        return [
            _LiveModelHandler(
                self._model_observer,
                run_key,
                "context",
                model_version,
                self._monotonic,
            )
        ]


class _LiveModelHandler(BaseCallbackHandler):
    def __init__(
        self,
        observer: LiveClassifierObserver,
        run_key: str,
        call: str,
        model_version: str,
        monotonic: Callable[[], float],
    ) -> None:
        self._observer = observer
        self._run_key = run_key
        self._call = call
        self._model_version = model_version
        self._monotonic = monotonic
        self._started: dict[UUID, float] = {}

    def on_chat_model_start(
        self,
        serialized: dict[str, Any],
        messages: list[list[BaseMessage]],
        *,
        run_id: UUID,
        **kwargs: Any,
    ) -> None:
        self._started.setdefault(run_id, self._monotonic())

    def on_llm_start(
        self,
        serialized: dict[str, Any],
        prompts: list[str],
        *,
        run_id: UUID,
        **kwargs: Any,
    ) -> None:
        self._started.setdefault(run_id, self._monotonic())

    def on_llm_end(self, response: LLMResult, *, run_id: UUID, **kwargs: Any) -> None:
        message = _first_message(response)
        usage = getattr(message, "usage_metadata", None)
        metadata = getattr(message, "response_metadata", None)
        provider_service_tier = (
            metadata.get("service_tier") if isinstance(metadata, Mapping) else None
        )
        self._observer.completed(
            run_key=self._run_key,
            call=self._call,
            model_version=self._model_version,
            model_ms=self._elapsed(run_id),
            usage=usage if isinstance(usage, Mapping) else None,
            provider_request_id=getattr(message, "id", None),
            provider_service_tier=(
                provider_service_tier if isinstance(provider_service_tier, str) else None
            ),
        )

    def on_llm_error(self, error: BaseException, *, run_id: UUID, **kwargs: Any) -> None:
        self._observer.failed(
            run_key=self._run_key,
            call=self._call,
            model_version=self._model_version,
            model_ms=self._elapsed(run_id),
            error=error,
        )

    def _elapsed(self, run_id: UUID) -> int | None:
        started = self._started.pop(run_id, None)
        if started is None:
            return None
        return max(0, round((self._monotonic() - started) * 1000))


def _first_message(response: LLMResult) -> BaseMessage | None:
    for generations in response.generations:
        for generation in generations:
            message = getattr(generation, "message", None)
            if isinstance(message, BaseMessage):
                return message
    return None


def build_live_context_classifier(
    models: ModelRegistry,
    prompts: PromptSource,
    index: ShortlistIndex,
    tokenizer: TokenCodec | None = None,
    callbacks: Callbacks = list,
    *,
    model_observer: LiveClassifierObserver | None = None,
    vectors: QueryVectors | None = None,
    effort: Effort | None = None,
    shortlist_items: int | None = None,
    window_tokens: int | None = None,
) -> ContextClassifier:
    """배포에 고정한 모델·토크나이저·정책을 한 자리에서 조립합니다.

    `effort`·`shortlist_items`·`window_tokens` 는 계측용 override 입니다. 안 주면
    배포값을 씁니다.

    `vectors` 를 주면 검색이 의미 축까지 세 축으로 돕니다. 안 주면 표면형·식별자 두
    축입니다 — 임베딩이 없거나 실패해도 cycle 이 죽지 않습니다.

    **`QueryVectors` 를 여기서 만들지 않습니다.** 부르는 쪽이 만들어 참조를 쥐고 있어야
    소요 표본(`query_ms`)을 읽을 수 있습니다.
    """
    # 배포값은 `LIVE_CONTEXT_NODE` 이고, `effort` override 는 **재보기 위한 것**입니다.
    # 같은 표본을 다른 강도로 돌려야 강도가 행동을 바꾸는지 갈립니다.
    spec = (
        LIVE_CONTEXT_NODE
        if effort is None
        else LIVE_CONTEXT_NODE.model_copy(update={"effort": effort})
    )
    policy = ClassificationPolicy(prompt=spec.prompt)
    if window_tokens is not None:
        # WINDOW 는 제값을 내는 입력의 대부분입니다 — 실측에서 가변분 1,152 중 721 이고
        # 판단 대상인 BATCH(52)의 14배입니다. H-2 는 "직전 발화" 가 값을 한다고 했지
        # 300 tok 짜리 창이 값을 한다고 하지 않았습니다. 팔로 갈라 잽니다.
        policy = replace(policy, max_window_tokens=window_tokens)
    if shortlist_items is not None:
        # 슬롯 수는 정책 상수라 스키마 enum 상한도 함께 움직입니다 — 스키마는 여전히
        # cycle 마다 같습니다. 계측용 override 이고 배포값은 12 입니다.
        policy = replace(policy, max_shortlist_items=shortlist_items)
    return LiveContextClassifier(
        models.chat_model(
            spec,
            max_retries=0,
            max_completion_tokens=LIVE_MAX_COMPLETION_TOKENS,
            service_tier=LIVE_SERVICE_TIER,
        ),
        spec,
        prompts,
        tokenizer or TiktokenCodec(),
        policy,
        callbacks,
        index=index,
        model_observer=model_observer,
        vectors=vectors,
    )
