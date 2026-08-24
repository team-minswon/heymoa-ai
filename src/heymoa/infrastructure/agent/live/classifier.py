from typing import cast

from langchain_core.callbacks.manager import AsyncCallbackManager
from langchain_core.language_models import BaseChatModel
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
from heymoa.infrastructure.config.live_context import LIVE_CONTEXT_NODE
from heymoa.infrastructure.llm.failures import is_retryable_llm_failure
from heymoa.infrastructure.llm.prompts import PromptSource
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec
from heymoa.infrastructure.observability import Callbacks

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
    ) -> None:
        self._graph = build_live_context_graph(
            model,
            prompts,
            tokenizer,
            policy,
            model_spec,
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


def build_live_context_classifier(
    models: ModelRegistry,
    prompts: PromptSource,
    tokenizer: TokenCodec | None = None,
    callbacks: Callbacks = list,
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
    )
