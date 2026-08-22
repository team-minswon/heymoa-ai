from typing import cast

from langchain_core.language_models import BaseChatModel

from heymoa.application.dto.live_context import ClassificationResult, ClassificationSnapshot
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.application.policies.nodes import NodeSpec
from heymoa.infrastructure.agent.live.graph import build_live_context_graph
from heymoa.infrastructure.agent.live.state import RESULT, RUN_KEY, SNAPSHOT
from heymoa.infrastructure.config.live_context import LIVE_CONTEXT_NODE
from heymoa.infrastructure.llm.prompts import PromptSource
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec

__all__ = ["LiveContextClassifier", "build_live_context_classifier"]


class LiveContextClassifier(ContextClassifier):
    def __init__(
        self,
        model: BaseChatModel,
        prompts: PromptSource,
        tokenizer: TokenCodec,
        policy: ClassificationPolicy,
        model_spec: NodeSpec,
    ) -> None:
        self._graph = build_live_context_graph(
            model,
            prompts,
            tokenizer,
            policy,
            model_spec,
        )

    async def classify(
        self, snapshot: ClassificationSnapshot, *, run_key: Tsid
    ) -> ClassificationResult:
        state = await self._graph.ainvoke({SNAPSHOT: snapshot, RUN_KEY: run_key})
        return cast(ClassificationResult, state[RESULT])


def build_live_context_classifier(
    models: ModelRegistry,
    prompts: PromptSource,
    tokenizer: TokenCodec | None = None,
) -> ContextClassifier:
    """배포에 고정한 모델·토크나이저·정책을 한 자리에서 조립합니다."""
    policy = ClassificationPolicy(prompt=LIVE_CONTEXT_NODE.prompt)
    return LiveContextClassifier(
        models.chat_model(LIVE_CONTEXT_NODE),
        prompts,
        tokenizer or TiktokenCodec(),
        policy,
        LIVE_CONTEXT_NODE,
    )
