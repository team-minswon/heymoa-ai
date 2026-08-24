import time
from collections.abc import Callable, Mapping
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
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.live.errors import LiveContractError, LiveRetryableError
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.application.policies.nodes import NodeSpec
from heymoa.infrastructure.agent.live.graph import build_live_context_graph
from heymoa.infrastructure.agent.live.state import RESULT, RUN_KEY, SNAPSHOT
from heymoa.infrastructure.config.live_context import LIVE_CONTEXT_NODE, configured_model_version
from heymoa.infrastructure.llm.failures import is_retryable_llm_failure
from heymoa.infrastructure.llm.prompts import PromptSource
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec
from heymoa.infrastructure.observability import Callbacks
from heymoa.infrastructure.observability.live_classifier import LiveClassifierObserver

__all__ = ["LiveContextClassifier", "build_live_context_classifier"]


class LiveContextClassifier(ContextClassifier):
    def __init__(
        self,
        model: BaseChatModel,
        prompts: PromptSource,
        tokenizer: TokenCodec,
        policy: ClassificationPolicy,
        model_spec: NodeSpec,
        callbacks: Callbacks = list,
        *,
        model_observer: LiveClassifierObserver | None = None,
        monotonic: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._model_observer = model_observer or LiveClassifierObserver()
        self._model_version = configured_model_version(model_spec)
        self._monotonic = monotonic
        self._graph = build_live_context_graph(
            model,
            prompts,
            tokenizer,
            policy,
            model_spec,
            self._model_callbacks,
        )
        self._callbacks = callbacks

    async def classify(
        self, snapshot: ClassificationSnapshot, *, run_key: str
    ) -> ClassificationResult:
        handlers = self._callbacks()
        manager = AsyncCallbackManager(list(handlers), list(handlers))
        config: RunnableConfig = {"callbacks": manager}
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
            raise
        return cast(ClassificationResult, state[RESULT])

    def _model_callbacks(self, run_key: str) -> list[BaseCallbackHandler]:
        return [
            _LiveModelHandler(
                self._model_observer,
                run_key,
                self._model_version,
                self._monotonic,
            )
        ]


class _LiveModelHandler(BaseCallbackHandler):
    def __init__(
        self,
        observer: LiveClassifierObserver,
        run_key: str,
        model_version: str,
        monotonic: Callable[[], float],
    ) -> None:
        self._observer = observer
        self._run_key = run_key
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
        self._observer.completed(
            run_key=self._run_key,
            model_version=self._model_version,
            model_ms=self._elapsed(run_id),
            usage=usage if isinstance(usage, Mapping) else None,
            provider_request_id=getattr(message, "id", None),
        )

    def on_llm_error(self, error: BaseException, *, run_id: UUID, **kwargs: Any) -> None:
        self._observer.failed(
            run_key=self._run_key,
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
    tokenizer: TokenCodec | None = None,
    callbacks: Callbacks = list,
    *,
    model_observer: LiveClassifierObserver | None = None,
) -> ContextClassifier:
    """배포에 고정한 모델·토크나이저·정책을 한 자리에서 조립합니다."""
    policy = ClassificationPolicy(prompt=LIVE_CONTEXT_NODE.prompt)
    return LiveContextClassifier(
        models.chat_model(LIVE_CONTEXT_NODE, max_retries=0),
        prompts,
        tokenizer or TiktokenCodec(),
        policy,
        LIVE_CONTEXT_NODE,
        callbacks,
        model_observer=model_observer,
    )
